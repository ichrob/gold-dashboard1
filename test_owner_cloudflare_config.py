"""Offline original-clock, exact wire and real RPC admission regressions."""
import copy
import io
import json
from concurrent.futures import Future, ThreadPoolExecutor
from datetime import datetime, timezone
from pathlib import Path
from threading import Event
from types import SimpleNamespace
import unittest
from unittest.mock import patch

import owner_cloudflare_config as config
import status_views as views


NOW = 1796817610000


def iso(ms):
    return datetime.fromtimestamp(ms / 1000, timezone.utc).isoformat(timespec='milliseconds').replace('+00:00', 'Z')


def raw(at=NOW, enabled=False, bound=False):
    return dict(schemaVersion=1, source='cloudflare-source-state',
                scope='dispatcher-configuration', readOnly=True, realOrders=False,
                observedAt=iso(at), classicDispatchEnabled=enabled, classicWriterBound=bound)


class ConfigurationTests(unittest.TestCase):
    def setUp(self):
        self.clocks = [NOW, 100000]
        self.cache = config.ConfigurationCache()
        self.enterContext(patch.object(config, '_cache', self.cache))
        self.enterContext(patch.object(config, '_clock', side_effect=lambda: tuple(self.clocks)))

    def observe(self, value):
        self.cache.observe(self.cache.begin_read(), value)
        return self.cache.snapshot()['observation']

    def test_shared_synthetic_fixture_matches_actual_python_emitter(self):
        fixture = json.loads((Path(__file__).parent / 'testdata/owner_cloudflare_config_v1.json').read_text())
        self.assertEqual(fixture['contract'], 'ownerCloudflareConfig/v1')
        self.assertIs(fixture['synthetic'], True)
        positive = [case for case in fixture['cases'] if case['expectedValid'] is True]
        self.assertEqual(len(positive), 4)
        for case in positive:
            with self.subTest(case=case['id']):
                self.cache = config.ConfigurationCache()
                self.clocks[0] = case['nowMs']
                expected = case[config.KEY]
                observation = expected['observation']
                if observation['observedAt'] is not None:
                    value = raw(enabled=observation['classicDispatchEnabled'] is True,
                                bound=observation['classicWriterBound'] is True)
                    value['observedAt'] = observation['observedAt']
                    self.observe(value)
                self.assertEqual(self.cache.snapshot(), expected)
                self.assertLessEqual(len(json.dumps(expected).encode('utf-8')), 1024)

    def test_missing_invalid_and_private_metadata_clear_prior_facts(self):
        cases = [None, [], raw() | {'privateToken': 'PRIVATE_TEST_SECRET'},
                 raw() | {'schemaVersion': True}, raw() | {'schemaVersion': 1.0},
                 raw() | {'readOnly': 1}, raw() | {'realOrders': 0},
                 raw() | {'source': 'another-source'}, raw() | {'scope': 'ledger-execution'},
                 raw() | {'classicDispatchEnabled': 'false'}, raw() | {'classicWriterBound': 0},
                 raw() | {'observedAt': None}]
        for bad in cases:
            with self.subTest(value=bad):
                self.cache = config.ConfigurationCache()
                self.observe(raw(enabled=True, bound=True))
                observation = self.observe(bad)
                self.assertEqual(observation, dict(state='unavailable', reason='invalid-evidence',
                    observedAt=None, classicDispatchEnabled=None, classicWriterBound=None))
                self.assertNotIn('PRIVATE_TEST_SECRET', repr(self.cache.__dict__))
                # A replay cannot restore the previously invalidated observation.
                self.assertEqual(self.observe(raw())['reason'], 'invalid-evidence')
                self.assertIsNone(self.cache.snapshot()['observation']['observedAt'])
        self.cache = config.ConfigurationCache()
        self.observe(raw())
        self.cache.observe(self.cache.begin_read())
        self.assertEqual(self.cache.snapshot()['observation']['reason'], 'source-unavailable')
        self.assertIsNone(self.cache.snapshot()['observation']['observedAt'])

    def test_original_rfc3339_grammar_and_offset_bounds(self):
        for original in ('2026-12-09T12:00:10Z', '2026-12-09T12:00:10.123456789Z',
                         '2026-12-09T13:00:10+01:00', '2026-12-09T11:00:10-01:00'):
            self.assertIsNotNone(config._timestamp(original))
        for original in ('2026-12-09T12:00:10+01:60', '2026-12-09T12:00:10+00:99',
                         '2026-12-09T12:00:10+24:00', '2026-12-09T12:00:10+01:02:03',
                         '2026-12-09 12:00:10Z', '2026-12-09T12:00:10z',
                         '2026-12-09T12:00:10.1234567890Z', '2026-02-30T12:00:10Z'):
            with self.subTest(original=original):
                self.assertIsNone(config._timestamp(original))
                self.assertEqual(self.observe(raw() | {'observedAt': original})['reason'], 'invalid-evidence')

    def test_original_status_ttl_is_inclusive_and_not_a_new_rule(self):
        with patch.dict(views.TTL, {'android-diagnostic-status': 2}):
            self.observe(raw())
            for delta, state in ((1999, 'observed'), (2000, 'observed'), (2001, 'unavailable')):
                self.clocks[:] = [NOW + delta, 100000 + delta]
                result = self.cache.snapshot()
                self.assertEqual(result['limits'], {'reportMaxAgeMs': 2000})
                self.assertEqual(result['observation']['state'], state)
                self.assertEqual(result['observation']['observedAt'], iso(NOW))
            self.assertEqual(result['observation']['reason'], 'source-stale')
        for invalid in (True, 30.0, 0, 86401):
            with patch.dict(views.TTL, {'android-diagnostic-status': invalid}):
                with self.assertRaises(ValueError):
                    self.cache.snapshot()

    def test_expired_future_and_both_clock_rollbacks_latch_until_new_source(self):
        cases = [('source-stale', (NOW + 30001, 130001)),
                 ('clock-changed', (NOW - 1, 100001)),
                 ('clock-changed', (NOW + 1, 99999))]
        for reason, clocks in cases:
            with self.subTest(reason=reason, clocks=clocks):
                self.clocks[:] = [NOW, 100000]
                self.cache = config.ConfigurationCache()
                self.observe(raw())
                self.clocks[:] = clocks
                unavailable = self.cache.snapshot()['observation']
                self.assertEqual(unavailable['reason'], reason)
                self.assertEqual(unavailable['observedAt'], iso(NOW))
                self.clocks[:] = [NOW, 100002]
                self.assertEqual(self.observe(raw())['reason'], reason)
                self.clocks[:] = [NOW + 2, 100003]
                self.assertEqual(self.observe(raw(NOW + 2))['state'], 'observed')
        self.cache = config.ConfigurationCache()
        self.clocks[:] = [NOW, 100000]
        self.assertEqual(self.observe(raw(NOW + 1))['reason'], 'source-future')
        self.clocks[:] = [NOW + 1, 100001]
        self.assertEqual(self.observe(raw(NOW + 1))['reason'], 'source-future')
        self.clocks[:] = [NOW + 2, 100002]
        self.assertEqual(self.observe(raw(NOW + 2))['state'], 'observed')

    def test_stalled_wall_clock_and_repeated_receipt_do_not_reset_monotonic_age(self):
        self.observe(raw())
        self.clocks[:] = [NOW + 100, 120000]
        self.assertEqual(self.observe(raw())['state'], 'observed')
        self.clocks[:] = [NOW + 100, 130001]
        self.assertEqual(self.cache.snapshot()['observation']['reason'], 'source-stale')

    def test_bad_clocks_and_conflicting_same_original_time_never_invent_facts(self):
        for clocks in ((float('nan'), 100), (NOW, float('inf')), (True, 100)):
            self.cache = config.ConfigurationCache()
            self.observe(raw())
            with patch.object(config, '_clock', return_value=clocks):
                self.assertEqual(self.cache.snapshot()['observation']['reason'], 'clock-changed')
        self.cache = config.ConfigurationCache()
        self.observe(raw())
        self.assertEqual(self.observe(raw(enabled=True))['reason'], 'invalid-evidence')
        self.assertIsNone(self.cache.snapshot()['observation']['observedAt'])

    def test_adapter_only_matching_regular_ack_and_total_size_bound(self):
        payload = {'action': 'report', 'report': {'reportId': 'a' * 32}}
        result = dict(ok=True, saved=True, reportId='a' * 32)
        self.observe(raw())
        self.assertEqual(config.attach_ack(payload, result)[config.KEY], self.cache.snapshot())
        self.assertEqual(result, dict(ok=True, saved=True, reportId='a' * 32))
        for body, reply in [(None, result), ({'action': 'register'}, result),
                            ({'action': 'report', 'report': {'workflowReport': {}}}, result),
                            (payload, result | {'ok': 1}), (payload, result | {'saved': False}),
                            (payload, result | {'reportId': 'b' * 32})]:
            with patch.object(config, 'snapshot') as read:
                self.assertIs(config.attach_ack(body, reply), reply)
                read.assert_not_called()
        oversized = result | {'existingData': 'x' * 7900}
        self.assertNotIn(config.KEY, config.attach_ack(payload, oversized))
        original = dict(status='ok', ownerCloudflareConfig={'old': True})
        with patch.object(config, 'snapshot', side_effect=RuntimeError('PRIVATE_FAILURE')):
            self.assertEqual(config.attach(original), {'status': 'ok'})
        self.assertEqual(original['ownerCloudflareConfig'], {'old': True})
        self.assertIs(config.attach_status('risk-paper', original), original)


class ConfigurationRpcTests(unittest.TestCase):
    def setUp(self):
        self.cache = config.ConfigurationCache()
        self.enterContext(patch.object(config, '_cache', self.cache))
        self.enterContext(patch.object(config, '_clock', return_value=(NOW, 100000)))
        self.enterContext(patch.dict('os.environ', {'BOB_SOURCE_D1_TOKEN': 'synthetic-test-token'}))

    def response(self, value):
        return io.BytesIO(json.dumps(value).encode())

    def test_actual_rpc_preserves_reports_and_rejects_missing_malformed_or_failed_metadata(self):
        ordinary = {'risk-paper': {'at': NOW / 1000, 'report': {'ok': True}}}
        cases = [(ordinary | {config.RAW_KEY: raw()}, 'observed', None),
                 (ordinary, 'unavailable', 'source-unavailable'),
                 (ordinary | {config.RAW_KEY: raw() | {'secret': 'PRIVATE'}}, 'unavailable', 'invalid-evidence')]
        for value, state, reason in cases:
            with patch.object(views, 'build_opener', return_value=SimpleNamespace(
                    open=lambda *args, **kwargs: self.response(value))) as opener:
                self.assertEqual(views.rpc({'op': 'read', 'views': []}), ordinary)
                self.assertEqual(opener.call_count, 1)
            observation = self.cache.snapshot()['observation']
            self.assertEqual((observation['state'], observation['reason']), (state, reason))
        with patch.object(views, 'build_opener', side_effect=OSError('PRIVATE_NETWORK_ERROR')):
            with self.assertRaises(OSError):
                views.rpc({'op': 'read', 'views': []})
        self.assertEqual(self.cache.snapshot()['observation']['reason'], 'source-unavailable')
        self.assertNotIn('PRIVATE', repr(self.cache.__dict__))

    def test_nonread_calls_and_optional_helper_failure_leave_existing_results_unchanged(self):
        with patch.object(config, 'begin_read') as begin, patch.object(config, 'observe_response') as observe, \
                patch.object(views, 'build_opener', return_value=SimpleNamespace(
                    open=lambda *args, **kwargs: self.response(True))):
            self.assertIs(views.rpc({'op': 'save'}), True)
            self.assertIs(views.rpc({'op': 'weekly-compute'}), True)
            begin.assert_not_called()
            observe.assert_not_called()
        ordinary = {'risk-paper': {'report': {'ok': True}}}
        with patch.object(self.cache, 'observe', side_effect=RuntimeError('PRIVATE_HELPER_ERROR')), \
                patch.object(views, 'build_opener', return_value=SimpleNamespace(
                    open=lambda *args, **kwargs: self.response(ordinary | {config.RAW_KEY: raw()}))):
            self.assertEqual(views.rpc({'op': 'read'}), ordinary)

    def test_real_parallel_rpc_owner_order_does_not_overwrite_newer_accepted_reply(self):
        entered, release = Event(), Event()
        def open_request(request, **kwargs):
            old = json.loads(request.data)['views'][0]['key'] == 'old'
            if old:
                entered.set()
                if not release.wait(2):
                    raise AssertionError('Old request was not released')
            return self.response({config.RAW_KEY: raw(NOW - 1 if old else NOW, enabled=not old)})
        with patch.object(views, 'build_opener', return_value=SimpleNamespace(open=open_request)), \
                ThreadPoolExecutor(2) as pool:
            first = pool.submit(views.rpc, {'op': 'read', 'views': [{'key': 'old'}]})
            try:
                self.assertTrue(entered.wait(2))
                self.assertEqual(views.rpc({'op': 'read', 'views': [{'key': 'new'}]}), {})
                newer = self.cache.snapshot()
            finally:
                release.set()
            self.assertEqual(first.result(timeout=2), {})
        self.assertEqual(self.cache.snapshot(), newer)
        self.assertIs(newer['observation']['classicDispatchEnabled'], True)

    def test_real_future_joiner_cannot_issue_ticket_or_refresh_receipt(self):
        entered, joined, release = Event(), Event(), Event()
        class ObservedFuture(Future):
            def result(self, timeout=None):
                joined.set()
                return super().result(timeout)
        packet = {'risk-paper': {'at': NOW / 1000, 'report': {'ok': True}}}
        def open_request(*args, **kwargs):
            entered.set()
            if not release.wait(2):
                raise AssertionError('Owner not released')
            return self.response(packet | {config.RAW_KEY: raw()})
        view = dict(name='risk-paper', key='default', since=0)
        with patch.object(views, 'Future', ObservedFuture), \
                patch.object(views, 'build_opener', return_value=SimpleNamespace(open=open_request)) as io_calls, \
                patch.object(config, 'begin_read', wraps=config.begin_read) as begin, \
                ThreadPoolExecutor(2) as pool:
            first = pool.submit(views._read_packets, [view])
            try:
                self.assertTrue(entered.wait(2))
                second = pool.submit(views._read_packets, [view])
                self.assertTrue(joined.wait(2))
            finally:
                release.set()
            self.assertEqual(first.result(timeout=2), packet)
            self.assertEqual(second.result(timeout=2), packet)
        self.assertEqual(io_calls.call_count, 1)
        self.assertEqual(begin.call_count, 1)
        self.assertEqual(self.cache.snapshot()['observation']['observedAt'], iso(NOW))


if __name__ == '__main__':
    unittest.main()
