import unittest
from unittest.mock import patch

import candle_signal_window as window


class DirectionalWindowTests(unittest.TestCase):
    def test_time_and_revision_must_bracket_the_actual_decision(self):
        heads = {key: {'revision': 2, 'digest': 'a' * 64} for key in window.SERIES}
        before = {'heads': heads, 'readCompletedAt': 1000}
        changed = {**heads, 'xaus/1h': {'revision': 4, 'digest': 'a' * 64}}
        with patch.object(window.time, 'time', return_value=2), \
                patch.object(window, 'observe_heads', return_value={'heads': changed, 'readCompletedAt': 2000}), \
                patch.object(window, 'exchange') as read:
            for decision in (1000, 3000, 1500):
                with self.assertRaises(ValueError):
                    window.decision_windows(before, decision, 'test')
            read.assert_not_called()

    def test_checked_full_snapshots_and_reject_later_change(self):
        identity = {'revision': 3, 'digest': 'b' * 64}
        heads = {key: dict(identity) for key in window.SERIES}
        before = {'heads': heads, 'readCompletedAt': 1000}
        with patch.object(window.time, 'time', return_value=2), \
                patch.object(window, 'observe_heads', return_value={'heads': heads, 'readCompletedAt': 2000}), \
                patch.object(window, 'verified_rows') as verify, \
                patch.object(window, 'exchange', return_value={'head': identity, 'rows': []}) as read:
            result = window.decision_windows(before, 1500, 'test')
            self.assertEqual(set(result['windows']), set(window.SERIES))
            self.assertEqual(verify.call_count, len(window.SERIES))
            read.return_value = {'head': {**identity, 'revision': 4}, 'rows': []}
            with self.assertRaises(ValueError):
                window.decision_windows(before, 1500, 'test')
