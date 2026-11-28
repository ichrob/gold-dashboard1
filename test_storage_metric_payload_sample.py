import unittest
from contextlib import contextmanager
from unittest.mock import patch
import storage_metric_payload_sample as preview_module
from storage_metric_payload_sample import sample, SQL, WINDOW_MS
from storage_metric_payload_benchmark import benchmark


class Connection:
    autocommit = True

    def __init__(self, fail=False):
        self.calls = []
        self.fail = fail
        self.in_tx = False

    @contextmanager
    def transaction(self):
        self.in_tx = True
        try:
            yield
        finally:
            self.in_tx = False

    def execute(self, sql, args=None):
        assert self.in_tx
        self.calls.append((sql, args))
        if sql == SQL and self.fail:
            raise RuntimeError('private failure detail')
        self.args = args
        return self

    def fetchall(self):
        start, _ = self.args
        return [('v1', 'product:private-example', start, start,
                 {'checkedAt': start, 'status': 'unavailable', 'private': 'secret-example'})]


class SampleTests(unittest.TestCase):
    def test_read_only_and_windows(self):
        c = Connection()
        now = 10 * WINDOW_MS
        r = sample(c, now_ms=now)
        self.assertEqual(r['status'], 'sampled')
        self.assertEqual(c.calls[0][0], 'SET TRANSACTION READ ONLY')
        self.assertEqual([args for sql, args in c.calls if sql == SQL],
                         [(now-(i+1)*WINDOW_MS, now-i*WINDOW_MS) for i in range(4)])
        self.assertEqual(r['total']['eligibleRows'], 4)
        self.assertEqual(r['families']['product']['repeatedTemplateRows'], 3)
        self.assertNotIn('private-example', str(r))
        self.assertNotIn('secret-example', str(r))
        self.assertIsNone(r['physicalBytesFreed'])
        self.assertFalse(c.in_tx)

    def test_error_no_partial_output(self):
        r = sample(Connection(fail=True), now_ms=10*WINDOW_MS)
        self.assertEqual(r['status'], 'unavailable')
        self.assertNotIn('private failure detail', str(r))
        self.assertNotIn('windows', r)

    def test_requires_dedicated_connection(self):
        c = Connection()
        c.autocommit = False
        with self.assertRaises(ValueError):
            sample(c, now_ms=10*WINDOW_MS)
        self.assertEqual(c.calls, [])

    def test_original_benchmark_roundtrip(self):
        rows = [('v1', 'display:5m', t, t, {'checkedAt': t, 'status': 'unavailable',
                 'reason': 'missing', 'metrics': {}}) for t in range(100)]
        r = benchmark(rows)
        self.assertTrue(r['roundtripVerified'])
        self.assertEqual(r['repeatedTemplateRows'], 99)
        self.assertGreater(r['logicalDifferenceBytes'], 0)


class RuntimePreviewTests(unittest.TestCase):
    def setUp(self):
        self.cache = patch.object(preview_module, '_RUNTIME_CACHE', None)
        self.next = patch.object(preview_module, '_RUNTIME_NEXT', 0.0)
        self.cache.start()
        self.next.start()
        self.addCleanup(self.cache.stop)
        self.addCleanup(self.next.stop)

    def test_disabled_does_not_connect(self):
        def fail():
            self.fail('connection attempted while disabled')
        with patch.dict('os.environ', {'BOB_STORAGE_METRIC_PREVIEW': '0'}):
            self.assertEqual(preview_module.runtime_preview(factory=fail)['status'],
                             'disabled')

    def test_caches_original_time_and_copies_result(self):
        calls = []
        @contextmanager
        def factory():
            calls.append(1)
            yield Connection()
        with patch.dict('os.environ', {'BOB_STORAGE_METRIC_PREVIEW': '1'}), \
                patch('ocr_workload_priority.status', return_value={
                    'maintenancePaused': False, 'maintenanceRunning': 0}):
            clock = 10 * WINDOW_MS / 1000
            first = preview_module.runtime_preview(factory=factory,
                monotonic=lambda: 100, wall_clock=lambda: clock)
            self.assertEqual(first['status'], 'sampled')
            first['status'] = 'changed-by-caller'
            second = preview_module.runtime_preview(factory=factory,
                monotonic=lambda: 101, wall_clock=lambda: clock + 30)
            self.assertEqual(second['status'], 'sampled')
            self.assertEqual(second['observedAtMs'], int(clock * 1000))
            self.assertEqual(calls, [1])
            self.assertIsNone(second['physicalBytesFreed'])

    def test_defers_during_ocr(self):
        def fail():
            self.fail('connection attempted during OCR')
        with patch.dict('os.environ', {'BOB_STORAGE_METRIC_PREVIEW': '1'}), \
                patch('ocr_workload_priority.status', return_value={
                    'maintenancePaused': True, 'maintenanceRunning': 0}):
            self.assertEqual(preview_module.runtime_preview(factory=fail)['status'],
                             'deferred-workload')

    def test_connection_error_is_redacted_and_cached(self):
        calls = []
        def factory():
            calls.append(1)
            raise RuntimeError('private connection data')
        with patch.dict('os.environ', {'BOB_STORAGE_METRIC_PREVIEW': '1'}), \
                patch('ocr_workload_priority.status', return_value={
                    'maintenancePaused': False, 'maintenanceRunning': 0}):
            result = preview_module.runtime_preview(factory=factory,
                monotonic=lambda: 10, wall_clock=lambda: 10000)
            self.assertEqual(result['status'], 'unavailable')
            self.assertNotIn('private connection data', str(result))
            preview_module.runtime_preview(factory=factory, monotonic=lambda: 11)
            self.assertEqual(calls, [1])


if __name__ == '__main__':
    unittest.main()
