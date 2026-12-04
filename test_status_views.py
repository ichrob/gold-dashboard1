import time
import unittest
from concurrent.futures import Future, ThreadPoolExecutor
from threading import Event
from unittest.mock import patch

import status_views as views


class StatusViewsTest(unittest.TestCase):
    def test_overlapping_cache_reads_share_io_and_recheck_each_callers_cutoff(self):
        entered, joined, release = Event(), Event(), Event()
        now = time.time()
        class ObservableFuture(Future):
            def result(self, timeout=None):
                joined.set()
                return super().result(timeout)
        def read(_):
            entered.set()
            if not release.wait(3):
                raise RuntimeError('test barrier timed out')
            return {'risk-paper': {'at':now - 1,'report':{'ok':True}}}
        old = views.describe('risk-paper')
        with patch.object(views,'Future',ObservableFuture), patch.object(views,'rpc',side_effect=read) as rpc, ThreadPoolExecutor(2) as pool:
            first = pool.submit(views.lookup,[old])
            self.assertTrue(entered.wait(2))
            second = pool.submit(views.lookup,[dict(old,since=now)])
            try:
                self.assertTrue(joined.wait(2))
            finally:
                release.set()
            self.assertTrue(first.result()['risk-paper']['ok'])
            self.assertEqual(second.result(),{})
            rpc.assert_called_once()

    def test_failed_cache_read_can_retry_and_different_filters_do_not_share(self):
        with patch.object(views,'rpc',side_effect=[OSError('unavailable'),{},{}]) as rpc:
            view = views.describe('signal-history',{'offset':0})
            with self.assertRaises(OSError):
                views.lookup([view])
            other = views.describe('signal-history',{'offset':100})
            with patch.dict(views._cache_reads,{(view['name'],view['key']):Future()}):
                self.assertEqual(views.lookup([other]),{})
            self.assertEqual(views.lookup([view]),{})
            self.assertEqual(rpc.call_count,3)

    def test_hit_does_not_open_origin(self):
        now = time.time()
        with patch.object(views, 'rpc', return_value={'risk-paper': {'at':now,'report':{'ok':True}}}), patch.object(views, 'load') as origin:
            result = views.single('risk-paper',None,123,'test',lambda *_:True)
            self.assertFalse(result['statusSource']['stale'])
            origin.assert_not_called()

    def test_invalidated_and_expired_snapshots_are_ignored(self):
        d = views.describe('risk-paper')
        for at in (time.time()-60,time.time()-1):
            with patch.dict(views._changed,{'risk-paper':time.time()}), patch.object(views,'rpc',return_value={'risk-paper':{'at':at,'report':{}}}):
                self.assertEqual(views.lookup([d]),{})

    def test_rejected_pairing_forces_new_read(self):
        with patch.object(views,'lookup',return_value={'android-diagnostic-status':{'old':True}}), patch.object(views,'load',return_value={'devices':[]}), patch.object(views,'rpc'):
            self.assertEqual(views.single('android-diagnostic-status',None,123,'test',lambda *_:False),{'devices':[]})

    def test_origin_timeout_is_identifiable_and_next_call_can_recover(self):
        from urllib.error import URLError
        for error in (TimeoutError(), URLError(TimeoutError())):
            with self.subTest(error=type(error).__name__), patch.object(views,'lookup',return_value={}), patch.object(views,'load',side_effect=[error,{'ok':True}]), patch.object(views,'rpc'):
                with self.assertRaises(views.StatusOriginTimeout):
                    views.single('risk-paper',None,123,'test',lambda *_:True)
                self.assertEqual(views.single('risk-paper',None,123,'test',lambda *_:True),{'ok':True})

    def test_queue_full_never_opens_another_origin(self):
        with patch.dict(views._pending,{i:None for i in range(32)}), patch.object(views,'lookup',return_value={}), patch.object(views,'load') as origin:
            with self.assertRaises(views.StatusQueueFull):
                views.single('risk-paper',None,123,'test',lambda *_:True)
            origin.assert_not_called()

    def test_join_timeout_is_distinct_from_completed_origin_failure(self):
        from unittest.mock import Mock
        key = ('risk-paper','default')
        for done, error, expected in ((False, TimeoutError(), views.StatusWaitTimeout),
                                      (True, views.StatusOriginTimeout(), views.StatusOriginTimeout)):
            future = Mock()
            future.result.side_effect = error
            future.done.return_value = done
            with patch.dict(views._pending,{key:future}), patch.object(views,'lookup',return_value={}), patch.object(views,'load') as origin:
                with self.assertRaises(expected):
                    views.single('risk-paper',None,123,'test',lambda *_:True)
                origin.assert_not_called()

