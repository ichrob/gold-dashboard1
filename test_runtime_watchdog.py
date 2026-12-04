import unittest
from unittest.mock import patch

import runtime_watchdog as w


class RuntimeWatchdogTests(unittest.TestCase):
    now = 1796388926

    def setUp(self):
        self.packet = {
            'at': self.now * 1000,
            'inputs': {'scanner': {'status': 'ok'}, 'push': {'ok': True},
                       'background': {'status': 'ok'}},
            'release': {'at': self.now * 1000, 'head': 'a' * 40, 'state': 'verified'},
        }
        self.enterContext(patch.object(w, '_report', {}))
        self.enterContext(patch.object(w, '_next_read', 0))
        self.read = self.enterContext(patch.object(w, 'read_receipt', return_value=self.packet))

    def test_status_reads_share_receipt_and_keep_domain_checks(self):
        self.packet['inputs']['scanner']['repairSupervision'] = {'state': 'stalled'}
        first = w.snapshot(self.now)
        self.assertEqual(first['health']['codes'], ['repair-watch-stalled'])
        self.assertEqual(first['deployment']['state'], 'verified')
        first['health']['codes'].clear()
        second = w.snapshot(self.now)
        self.assertEqual(second['health']['codes'], ['repair-watch-stalled'])
        self.assertEqual(second['scheduler'], 'cloudflare')
        self.read.assert_called_once_with()

    def test_stale_or_failed_observer_never_starts_a_render_probe(self):
        with patch.object(w.watchdog, 'probe', side_effect=AssertionError):
            w.snapshot(self.now)
            self.read.side_effect = OSError()
            w._next_read = 0
            result = w.snapshot(self.now + 500)
        self.assertEqual(result['health']['state'], 'stale')
        self.assertFalse(result['running'])

    def test_future_receipt_never_confirms_health(self):
        self.assertEqual(w.snapshot(self.now - 1)['health']['state'], 'not-checked')

    def test_unknown_release_remains_unconfirmed(self):
        self.packet['release']['state'] = 'unconfirmed'
        report = w.snapshot(self.now)
        self.assertEqual(report['deployment']['state'], 'unconfirmed')
        self.assertEqual(report['health']['state'], 'ok')

    def test_stale_release_clock_is_preserved(self):
        self.packet['release']['at'] -= 2000000
        self.assertEqual(w.snapshot(self.now)['deployment']['state'], 'stale')
