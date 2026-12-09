"""Real Push HTTP/ACK and report-admission boundaries, with offline DB storage."""
import copy
import http.client
import json
import threading
import unittest
from contextlib import contextmanager
from datetime import datetime, timezone
from types import SimpleNamespace
from unittest.mock import patch

import android_telemetry
import owner_product_evidence as evidence
import owner_cloudflare_config
import push_server
import report_admission
from test_owner_product_evidence import NOW, iso, report, source, source_context


class OfflineDatabase:
    def __init__(self):
        self.active = False
        self.events = []
        self.saved = []
        self.fail_commit = False
        self.paired = True

    @contextmanager
    def connect(self):
        self.events.append('enter')
        self.active = True
        try:
            yield self
            self.commit()
        finally:
            self.active = False
            self.events.append('exit')

    def commit(self):
        if self.fail_commit:
            raise ValueError('Synthetic commit rollback')
        self.events.append('commit')

    def execute(self, sql, args=()):
        self.events.append(sql)
        if sql.startswith('SET '):
            return None
        if sql.startswith('SELECT token_hash,workflow_reports FROM'):
            digest = android_telemetry.token_hash('a' * 64)
            row = (digest, []) if self.paired and args == (digest,) else None
            return SimpleNamespace(fetchone=lambda: row)
        if sql.startswith('UPDATE bob_android_diagnostic_devices SET payload='):
            self.saved.append(json.loads(args[0]))
            return SimpleNamespace(rowcount=1)
        if sql.startswith('SELECT token_hash,revoked,CASE'):
            return SimpleNamespace(fetchall=lambda: [])
        raise AssertionError('Unexpected additional database operation')


class ProductEvidenceHttpTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.server = push_server.ThreadingHTTPServer(('127.0.0.1', 0), push_server.Handler)
        cls.thread = threading.Thread(target=cls.server.serve_forever,
                                      kwargs={'poll_interval': 0.01})
        cls.thread.start()

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()
        cls.thread.join(timeout=2)

    def setUp(self):
        self.database = OfflineDatabase()
        self.cache = evidence.EvidenceCache()
        self.cache.observe(self.cache.begin_read(), report('quote'),
                           source_context(), NOW)
        self.enterContext(patch.object(evidence, '_cache', self.cache))
        self.enterContext(patch.object(owner_cloudflare_config, '_cache', owner_cloudflare_config.ConfigurationCache()))
        self.enterContext(patch.object(evidence, '_clock', return_value=NOW))
        self.enterContext(patch.object(push_server, 'db', self.database.connect))
        self.enterContext(patch.object(push_server, 'PUSH_SERVICE_TOKEN', 'service-fixture'))
        self.enterContext(patch.object(push_server.Handler, 'log_message'))
        self.enterContext(patch.object(android_telemetry.handset_cloud, 'enabled', return_value=False))
        self.enterContext(patch.dict('os.environ', {'BOB_SOURCE_D1_TOKEN': ''}))
        self.enterContext(patch('status_views.invalidate'))
        self.enterContext(patch('android_list.status', return_value=[]))

    def request(self, path, body=None, *, token='service-fixture'):
        connection = http.client.HTTPConnection('127.0.0.1', self.server.server_port, timeout=2)
        try:
            connection.request('GET' if body is None else 'POST', path,
                               None if body is None else json.dumps(body),
                               {'Content-Type': 'application/json', 'X-Bob-Push-Token': token})
            response = connection.getresponse()
            return response.status, json.loads(response.read())
        finally:
            connection.close()

    def payload(self):
        value = dict(reportId='c' * 32, observedAt=datetime.now(timezone.utc).isoformat(),
                     appVersionCode=11668, lastCode='NONE', lastEventAt=None,
                     **{key: False for key in android_telemetry.BOOLS})
        return dict(action='report', token='a' * 64, report=value)

    def post_db_snapshot(self):
        self.assertFalse(self.database.active, 'Optional metadata must follow DB context exit')
        self.assertIn('commit', self.database.events)
        self.assertEqual(self.database.events[-1], 'exit')
        return self.cache.snapshot(NOW)

    def test_actual_snapshot_ack_after_auth_storage_commit_without_extra_query(self):
        payload = self.payload()
        before = copy.deepcopy(payload)
        with patch.object(evidence, 'snapshot', side_effect=self.post_db_snapshot) as read:
            status, result = self.request('/android-diagnostics', payload)
        self.assertEqual(status, 200)
        self.assertEqual(result, dict(ok=True, saved=True, reportId='c' * 32,
            diagnosticCapabilities={'pinProbeInterruptionReasonV1': True},
            ownerProductEvidence=self.cache.snapshot(NOW),
            ownerCloudflareConfig=owner_cloudflare_config.snapshot()))
        self.assertEqual(self.database.saved, [payload['report']])
        self.assertEqual(payload, before)
        self.assertEqual(read.call_count, 1)
        queries = [x for x in self.database.events if x.startswith(('SET ', 'SELECT ', 'UPDATE '))]
        self.assertEqual(len(queries), 3)
        self.assertLess(len(json.dumps(result).encode()), 8192)
        self.assertNotIn('a' * 64, json.dumps(result))

    def test_authentication_and_invalid_input_never_read_optional_cache(self):
        with patch.object(evidence, 'snapshot') as read:
            self.assertEqual(self.request('/android-diagnostics', self.payload(), token='wrong')[0], 401)
            self.assertEqual(self.database.events, [])
            self.database.paired = False
            self.assertEqual(self.request('/android-diagnostics', self.payload())[0], 401)
            self.database.paired = True
            bad = self.payload()
            bad['report']['extra'] = True
            self.assertEqual(self.request('/android-diagnostics', bad)[0], 400)
            read.assert_not_called()
        self.assertEqual(self.database.saved, [])

    def test_failed_commit_never_attaches_and_optional_cache_error_does_not_fail_ack(self):
        self.database.fail_commit = True
        with patch.object(evidence, 'snapshot') as read:
            status, result = self.request('/android-diagnostics', self.payload())
            self.assertEqual(status, 400)
            self.assertNotIn('ownerProductEvidence', result)
            read.assert_not_called()
        self.database.fail_commit = False
        with patch.object(evidence, 'snapshot', side_effect=RuntimeError('PRIVATE_ERROR')):
            status, result = self.request('/android-diagnostics', self.payload())
        self.assertEqual((status, result['saved']), (200, True))
        self.assertNotIn('ownerProductEvidence', result)
        self.assertEqual(result['diagnosticCapabilities'], {'pinProbeInterruptionReasonV1': True})

    def test_existing_private_status_get_uses_same_snapshot_only_after_existing_read(self):
        with patch.object(evidence, 'snapshot', side_effect=self.post_db_snapshot) as read:
            status, result = self.request('/android-diagnostic-status', token='wrong')
            self.assertEqual(status, 401)
            read.assert_not_called()
            self.assertEqual(self.database.events, [])
            status, result = self.request('/android-diagnostic-status')
        self.assertEqual(status, 200)
        self.assertEqual(result, dict(status='not-paired', readOnly=True, remoteControl=False,
            listImports=[], devices=[], ownerProductEvidence=self.cache.snapshot(NOW),
            ownerCloudflareConfig=owner_cloudflare_config.snapshot()))
        self.assertEqual(read.call_count, 1)
        self.assertEqual(len([x for x in self.database.events if x.startswith('SELECT ')]), 1)
        self.assertEqual(len([x for x in self.database.events if x.startswith('SET ')]), 2)

    def test_product_audit_capacity_timeout_returns_real_http_503_before_db_or_cache_ticket(self):
        with patch.object(report_admission, 'read', side_effect=TimeoutError('PRIVATE_POOL_STATE')) as admitted, \
                patch.object(evidence, 'begin_read') as ticket, \
                patch.object(evidence, 'snapshot') as snapshot:
            status, result = self.request('/product-audit')
        self.assertEqual(status, 503)
        self.assertEqual(result, dict(error='Lesebericht vorübergehend belegt',
                                      retryable=True, dataComplete=False))
        self.assertEqual(self.database.events, [])
        admitted.assert_called_once()
        self.assertEqual(admitted.call_args.args[0], 'product-audit')
        ticket.assert_not_called()
        snapshot.assert_not_called()
        self.assertNotIn('PRIVATE_POOL_STATE', json.dumps(result))

    def test_write_invalidation_follows_successful_context_exit_and_preserved_is_unchanged(self):
        cases = [('/list-correction', dict(action='save'), 'list_corrections.handle', dict(saved=True)),
                 ('/decision-audit/write', dict(mode='simulation-sync'), 'decision_audit.handle',
                  dict(ok=True, products=10))]
        for path, body, target, reply in cases:
            for fail_commit in (True, False):
                with self.subTest(path=path, rollback=fail_commit):
                    self.database.events.clear()
                    self.database.fail_commit = fail_commit
                    def invalidate():
                        self.assertFalse(self.database.active)
                        self.assertEqual(self.database.events[-1], 'exit')
                    with patch(target, return_value=reply), \
                            patch.object(evidence, 'invalidate', side_effect=invalidate) as changed:
                        status, _ = self.request(path, body)
                    self.assertEqual(status, 400 if fail_commit else 200)
                    self.assertEqual(changed.call_count, 0 if fail_commit else 1)
        with patch('decision_audit.handle', return_value=dict(ok=True, preserved=True)), \
                patch.object(evidence, 'invalidate') as changed:
            self.assertEqual(self.request('/decision-audit/write', dict(mode='simulation-sync'))[0], 200)
            changed.assert_not_called()

    def test_only_exact_regular_saved_ack_gets_metadata(self):
        payload = self.payload()
        good = dict(ok=True, saved=True, reportId='c' * 32)
        cases = [(None, good), ({'action': 'register'}, good),
                 ({'action': 'report', 'report': {'workflowReport': payload['report']}}, good),
                 (payload, good | {'ok': 1}), (payload, good | {'saved': False}),
                 (payload, good | {'reportId': 'd' * 32})]
        with patch.object(evidence, 'snapshot') as read:
            for request, response in cases:
                self.assertIs(evidence.attach_ack(request, response), response)
            read.assert_not_called()


class ProductAuditAdmissionTests(unittest.TestCase):
    def test_join_after_invalidation_never_republishes_old_owner_under_a_new_ticket(self):
        cache = evidence.EvidenceCache()
        started, release, joined = threading.Event(), threading.Event(), threading.Event()
        returned, failures, events = [], [], []
        old = report('quote')

        @contextmanager
        def database():
            events.append('enter')
            yield object()
            events.append('exit')

        def reader(conn, *, source_context):
            source_context.update(evidence.context_from_feed(source(), iso(NOW - 3600000)))
            source_context['auditFeedBinding'] = evidence.audit.feed_binding(source())
            started.set()
            if not release.wait(2):
                raise AssertionError('Owner not released')
            return old

        def request():
            try:
                returned.append(push_server.read_product_audit_report())
            except BaseException as exc:
                failures.append(exc)

        with patch.object(evidence, '_cache', cache), patch.object(evidence, '_clock', return_value=NOW), \
                patch.object(push_server, 'db', database), \
                patch.object(push_server.degiro_product_audit, 'read', side_effect=reader) as actual_read, \
                patch.object(evidence, 'begin_read', wraps=evidence.begin_read) as begin:
            owner = threading.Thread(target=request)
            follower = threading.Thread(target=request)
            owner.start()
            try:
                self.assertTrue(started.wait(2))
                cache.invalidate(NOW + 1)
                with report_admission._lock:
                    future = report_admission._pending['product-audit']
                original_wait = future.result
                def wait(*args, **kwargs):
                    joined.set()
                    return original_wait(*args, **kwargs)
                with patch.object(future, 'result', side_effect=wait):
                    follower.start()
                    self.assertTrue(joined.wait(2))
                    release.set()
                    owner.join(2)
                    follower.join(2)
            finally:
                release.set()
                owner.join(2)
                if follower.ident is not None:
                    follower.join(2)
        self.assertFalse(failures)
        self.assertFalse(owner.is_alive() or follower.is_alive())
        self.assertEqual(returned, [old, old])
        self.assertEqual(actual_read.call_count, 1)
        self.assertEqual(begin.call_count, 1)
        self.assertEqual(events, ['enter', 'exit'])
        self.assertEqual(cache.snapshot(NOW + 2)['observation']['reason'], 'generation-changed')

    def test_owner_publishes_only_after_context_success_and_projection_exception_is_optional(self):
        cache = evidence.EvidenceCache()
        events = []
        @contextmanager
        def database():
            events.append('enter')
            yield object()
            events.append('exit')
        def reader(conn, *, source_context):
            source_context.update(evidence.context_from_feed(source(), iso(NOW - 3600000)))
            source_context['auditFeedBinding'] = evidence.audit.feed_binding(source())
            return report('quote')
        real_project = evidence._project
        def project(*args, **kwargs):
            self.assertEqual(events[-1], 'exit')
            return real_project(*args, **kwargs)
        with patch.object(evidence, '_cache', cache), patch.object(evidence, '_clock', return_value=NOW), \
                patch.object(push_server, 'db', database), \
                patch.object(push_server.degiro_product_audit, 'read', side_effect=reader):
            with patch.object(evidence, '_project', side_effect=project):
                self.assertEqual(push_server.read_product_audit_report(), report('quote'))
            self.assertEqual(cache.snapshot(NOW)['observation']['state'], 'observed')
            with patch.object(evidence, '_project', side_effect=RuntimeError('synthetic')):
                self.assertEqual(push_server.read_product_audit_report(), report('quote'))
            self.assertEqual(cache.snapshot(NOW)['observation']['reason'], 'invalid-evidence')
            @contextmanager
            def rollback():
                yield object()
                raise ValueError('Synthetic rollback')
            before = cache.snapshot(NOW)
            with patch.object(push_server, 'db', rollback), patch.object(evidence, 'observe_view') as observe:
                with self.assertRaises(ValueError):
                    push_server.read_product_audit_report()
                observe.assert_not_called()
            self.assertEqual(cache.snapshot(NOW), before)


if __name__ == '__main__':
    unittest.main()
