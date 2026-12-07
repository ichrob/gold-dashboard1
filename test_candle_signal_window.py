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


class DispatchRevisionTests(unittest.TestCase):
    def test_first_direction_uses_only_the_collector_revisions_received_before_it(self):
        revisions = {key: 2 for key in window.SERIES}
        heads = {key: {'revision': 2, 'digest': 'c' * 64} for key in revisions}
        after = {'heads': heads, 'readCompletedAt': 1600}
        with patch.object(window.time, 'time', return_value=1):
            before = window.dispatch_observation(revisions)
        revisions['xaus/1h'] = 3
        with patch.object(window.time, 'time', return_value=2), \
                patch.object(window, 'verified_windows', return_value={'proof': True}) as read:
            self.assertEqual(window.collector_windows(before, 1500, after, 'test')['windows'], {'proof':True})
            read.assert_called_once_with(after, 'test')
            after['heads']['xaus/1h']['revision'] = 3
            self.assertIsNone(window.collector_windows(before, 1500, after, 'test'))
            self.assertEqual(read.call_count, 1)
            for clock in (500, 1800, 3000):
                with self.assertRaises(ValueError):
                    window.collector_windows(before, clock, after, 'test')
        for bad in (None, {}, {'xaus/1h':2}, {**revisions, 'xaus/1h':True}):
            self.assertIsNone(window.dispatch_observation(bad))

    def test_first_capture_survives_changed_revision_and_arms_next_decision(self):
        import candle_signal_receipt as capture
        import os
        from contextlib import ExitStack
        with ExitStack() as stack:
            for key, value in dict(_saved=False, _before=None, _retry_at=0, _shadow_attempts=0,
                                   _shadow_saved=False).items():
                stack.enter_context(patch.object(capture,key,value))
            lock = stack.enter_context(patch.object(capture,'_lock'))
            saved = stack.enter_context(patch.object(capture,'_store',return_value='digest'))
            stack.enter_context(patch.dict(os.environ,{'BOB_SOURCE_D1_TOKEN':'test'}))
            after = {'heads':{}, 'readCompletedAt':1600}
            stack.enter_context(patch.object(window,'observe_heads',return_value=after))
            stack.enter_context(patch.object(window,'collector_windows',return_value=None))
            capture._publish('{}', {'analysisRequestedAt':1500}, {'receivedByPushAt':1000})
            self.assertTrue(capture._saved)
            self.assertIs(capture._before,after)
            self.assertEqual(capture._shadow_attempts,1)
            self.assertFalse(capture._shadow_saved)
            self.assertEqual(saved.call_count,1)
            lock.release.assert_called_once()

    def test_later_direction_uses_its_own_dispatch_within_the_existing_budget(self):
        import candle_signal_receipt as capture
        import os
        from contextlib import ExitStack
        with ExitStack() as stack:
            for key, value in dict(_saved=True, _before={'readCompletedAt':1000}, _retry_at=0,
                                   _shadow_attempts=1, _shadow_saved=False).items():
                stack.enter_context(patch.object(capture, key, value))
            stack.enter_context(patch.object(capture, '_lock'))
            stack.enter_context(patch.dict(os.environ, {'BOB_SOURCE_D1_TOKEN':'test'}))
            store = stack.enter_context(patch.object(capture, '_store', return_value='digest'))
            after = {'heads':{}, 'readCompletedAt':1600}
            stack.enter_context(patch.object(window, 'observe_heads', return_value=after))
            windows = {'collectorBefore':{'receivedByPushAt':1400}, 'after':after, 'windows':{}}
            fresh = stack.enter_context(patch.object(window, 'collector_windows', return_value=windows))
            fallback = stack.enter_context(patch.object(window, 'decision_windows', return_value={}))
            result = {'analysisRequestedAt':1500}
            capture._publish('current input', result, windows['collectorBefore'])
            fresh.assert_called_once_with(windows['collectorBefore'], 1500, after, 'test')
            fallback.assert_not_called()
            evidence = store.call_args.args[0]
            self.assertEqual((evidence['version'], evidence['evaluatorInput']), (3, 'current input'))
            self.assertIs(evidence['externalD1'], windows)
            self.assertTrue(capture._shadow_saved)
            self.assertEqual(capture._shadow_attempts, 2)

            capture._shadow_saved = False
            capture._shadow_attempts = 4
            capture._before = {'readCompletedAt':1200}
            capture._publish('last fallback', result, windows['collectorBefore'])
            fallback.assert_called_once_with({'readCompletedAt':1200}, 1500, 'test')
            self.assertEqual(fresh.call_count, 1)
            self.assertEqual(store.call_args.args[0]['version'], 2)
