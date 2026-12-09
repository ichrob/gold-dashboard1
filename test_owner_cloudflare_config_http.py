"""Actual Push HTTP boundaries; fake DB rejects every additional SQL operation."""
import http.client
import io
import json
import threading
import time
from datetime import datetime, timezone
from types import SimpleNamespace
import unittest
from unittest.mock import patch

import android_telemetry
import owner_cloudflare_config as config
import owner_product_evidence as products
import push_server
import status_views as views
import test_owner_product_evidence as product_fixture
import test_owner_product_evidence_http as product_http
from test_owner_cloudflare_config import NOW, raw


class OfflineDatabase(product_http.OfflineDatabase):
    def execute(self, sql, args=()):
        if sql.startswith('SELECT left(token_hash,12)'):
            self.events.append(sql)
            return SimpleNamespace(fetchall=lambda: [])
        return super().execute(sql, args)


class ConfigurationHttpTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.server = push_server.ThreadingHTTPServer(('127.0.0.1', 0), push_server.Handler)
        cls.thread = threading.Thread(target=cls.server.serve_forever, kwargs={'poll_interval': 0.01})
        cls.thread.start()

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()
        cls.thread.join(timeout=2)

    def setUp(self):
        self.database = OfflineDatabase()
        self.cache = config.ConfigurationCache()
        self.enterContext(patch.object(config, '_cache', self.cache))
        self.enterContext(patch.object(config, '_clock', return_value=(NOW, 100000)))
        self.cache.observe(self.cache.begin_read(), raw())
        product_cache = products.EvidenceCache()
        product_cache.observe(product_cache.begin_read(), product_fixture.report(*products.V1_CODES),
                              product_fixture.source_context(), NOW)
        self.enterContext(patch.object(products, '_cache', product_cache))
        self.enterContext(patch.object(products, '_clock', return_value=NOW))
        self.enterContext(patch.object(push_server, 'db', self.database.connect))
        self.enterContext(patch.object(push_server, 'PUSH_SERVICE_TOKEN', 'synthetic-service-token'))
        self.enterContext(patch.object(push_server.Handler, 'log_message'))
        self.enterContext(patch.object(android_telemetry.handset_cloud, 'enabled', return_value=False))
        self.enterContext(patch.dict('os.environ', {'BOB_SOURCE_D1_TOKEN': ''}))
        self.enterContext(patch('report_window.active', return_value=False))
        self.enterContext(patch('status_views.invalidate'))
        self.enterContext(patch('android_list.status', return_value=[]))

    def request(self, path, body=None, token='synthetic-service-token'):
        conn = http.client.HTTPConnection('127.0.0.1', self.server.server_port, timeout=2)
        try:
            conn.request('GET' if body is None else 'POST', path,
                         None if body is None else json.dumps(body),
                         {'Content-Type': 'application/json', 'X-Bob-Push-Token': token})
            response = conn.getresponse()
            data = response.read()
            self.assertLessEqual(len(data), 8192)
            return response.status, json.loads(data)
        finally:
            conn.close()

    def payload(self):
        report = dict(reportId='b' * 32, observedAt=datetime.now(timezone.utc).isoformat(),
                      appVersionCode=11715, lastCode='NONE', lastEventAt=None,
                      **{key: False for key in android_telemetry.BOOLS})
        return dict(action='report', token='a' * 64, report=report)

    def post_db_snapshot(self):
        self.assertFalse(self.database.active)
        self.assertEqual(self.database.events[-1], 'exit')
        self.assertIn('commit', self.database.events)
        return self.cache.snapshot()

    def test_real_regular_ack_after_commit_combines_both_bounded_projections_without_io(self):
        with patch.object(config, 'snapshot', side_effect=self.post_db_snapshot) as read, \
                patch.object(views, 'rpc', side_effect=AssertionError('No RPC from ACK')):
            status, result = self.request('/android-diagnostics', self.payload())
        self.assertEqual(status, 200)
        self.assertEqual(result, dict(ok=True, saved=True, reportId='b' * 32,
            diagnosticCapabilities={'pinProbeInterruptionReasonV1': True},
            ownerProductEvidence=products.snapshot(), ownerCloudflareConfig=self.cache.snapshot()))
        self.assertEqual(len(result['ownerProductEvidence']['observation']['codes']), 21)
        self.assertEqual(read.call_count, 1)
        self.assertEqual(len(self.database.saved), 1)
        self.assertEqual(len([x for x in self.database.events if x.startswith(('SET ', 'SELECT ', 'UPDATE '))]), 3)
        self.assertNotIn('a' * 64, json.dumps(result))

    def test_failed_auth_validation_pairing_or_commit_never_reads_configuration_cache(self):
        with patch.object(config, 'snapshot') as read:
            self.assertEqual(self.request('/android-diagnostics', self.payload(), token='wrong')[0], 401)
            self.assertEqual(self.database.events, [])
            self.database.paired = False
            self.assertEqual(self.request('/android-diagnostics', self.payload())[0], 401)
            self.database.paired = True
            invalid = self.payload()
            invalid['report']['extra'] = True
            self.assertEqual(self.request('/android-diagnostics', invalid)[0], 400)
            self.database.fail_commit = True
            self.assertEqual(self.request('/android-diagnostics', self.payload())[0], 400)
            read.assert_not_called()

    def test_optional_cache_failure_preserves_successful_actual_ack(self):
        with patch.object(config, 'snapshot', side_effect=RuntimeError('PRIVATE_CONFIG_FAILURE')):
            status, result = self.request('/android-diagnostics', self.payload())
        self.assertEqual((status, result['ok'], result['saved']), (200, True, True))
        self.assertNotIn(config.KEY, result)
        self.assertEqual(result['ownerProductEvidence'], products.snapshot())
        self.assertEqual(result['diagnosticCapabilities'], {'pinProbeInterruptionReasonV1': True})
        self.assertNotIn('PRIVATE_CONFIG_FAILURE', json.dumps(result))

    def test_private_origin_status_uses_cache_only_after_original_read_and_auth(self):
        with patch.object(config, 'snapshot', side_effect=self.post_db_snapshot) as read, \
                patch.object(views, 'rpc', side_effect=AssertionError('No new RPC from status')):
            self.assertEqual(self.request('/android-diagnostic-status', token='wrong')[0], 401)
            read.assert_not_called()
            self.assertEqual(self.database.events, [])
            status, result = self.request('/android-diagnostic-status')
        self.assertEqual(status, 200)
        self.assertEqual(result[config.KEY], self.cache.snapshot())
        self.assertEqual(read.call_count, 1)
        self.assertEqual(len([x for x in self.database.events if x.startswith('SELECT ')]), 1)
        self.assertEqual(len([x for x in self.database.events if x.startswith('SET ')]), 2)

    def test_real_d1_rpc_cache_hit_observes_current_metadata_without_origin_or_new_queries(self):
        # A previously stored report may contain an affirmative old annotation.
        cached = dict(devices=[], readOnly=True, ownerCloudflareConfig={'obsolete': True})
        packet = {'android-diagnostic-status': {'at': time.time(), 'report': cached},
                  config.RAW_KEY: raw()}
        def open_request(request, **kwargs):
            self.assertEqual(json.loads(request.data)['op'], 'read')
            return io.BytesIO(json.dumps(packet).encode())
        with patch.dict('os.environ', {'BOB_SOURCE_D1_TOKEN': 'synthetic-cloud-token'}), \
                patch.object(views, 'build_opener', return_value=SimpleNamespace(open=open_request)) as rpc_io, \
                patch.object(views, 'load', side_effect=AssertionError('No origin for eligible D1 hit')):
            status, result = self.request('/android-diagnostic-status')
        self.assertEqual(status, 200)
        self.assertEqual(result[config.KEY], self.cache.snapshot())
        self.assertNotIn('obsolete', result[config.KEY])
        self.assertEqual(cached[config.KEY], {'obsolete': True})
        self.assertEqual(rpc_io.call_count, 1)
        queries = [x for x in self.database.events if x.startswith('SELECT ')]
        self.assertEqual(len(queries), 1)
        self.assertTrue(queries[0].startswith('SELECT left(token_hash,12)'))

    def test_overview_only_decorates_authenticated_eligible_android_report(self):
        report = dict(devices=[], ownerCloudflareConfig={'obsolete': True})
        found = {'android-diagnostic-status': report, 'risk-paper': {'original': True}}
        with patch.dict('os.environ', {'BOB_SOURCE_D1_TOKEN': 'synthetic-cloud-token'}), \
                patch.object(views, 'lookup', return_value=found) as lookup, \
                patch.object(config, 'snapshot', wraps=self.cache.snapshot) as read:
            self.assertEqual(self.request('/status-overview?android-diagnostic-status,risk-paper', token='wrong')[0], 401)
            lookup.assert_not_called()
            read.assert_not_called()
            with patch.object(views, 'pairing_matches', return_value=False):
                status, result = self.request('/status-overview?android-diagnostic-status,risk-paper')
            self.assertEqual((status, result), (200, {'risk-paper': {'original': True}}))
            read.assert_not_called()
            status, result = self.request('/status-overview?android-diagnostic-status,risk-paper')
        self.assertEqual(status, 200)
        self.assertEqual(result['risk-paper'], {'original': True})
        self.assertEqual(result['android-diagnostic-status'][config.KEY], self.cache.snapshot())
        self.assertEqual(read.call_count, 1)
        self.assertEqual(report[config.KEY], {'obsolete': True})

    def test_window_hit_cannot_replay_old_annotation_or_bypass_existing_pairing_check(self):
        report = dict(devices=[], ownerCloudflareConfig={'obsolete': True},
                      statusSource={'ageSeconds': 1, 'snapshot': True})
        with patch.dict('os.environ', {'BOB_SOURCE_D1_TOKEN': 'synthetic-cloud-token'}), \
                patch('report_window.active', return_value=True), \
                patch('report_window.read_report', return_value=report), \
                patch.object(views, 'rpc', side_effect=AssertionError('No extra RPC for window')), \
                patch.object(config, 'snapshot', side_effect=RuntimeError('PRIVATE_FAILURE')) as read:
            with patch.object(views, 'pairing_matches', return_value=False):
                self.assertEqual(self.request('/android-diagnostic-status')[0], 503)
            read.assert_not_called()
            status, result = self.request('/android-diagnostic-status')
        self.assertEqual(status, 200)
        self.assertNotIn(config.KEY, result)
        self.assertNotIn('PRIVATE_FAILURE', json.dumps(result))
        self.assertEqual(read.call_count, 1)
        self.assertEqual(report[config.KEY], {'obsolete': True})


if __name__ == '__main__':
    unittest.main()
