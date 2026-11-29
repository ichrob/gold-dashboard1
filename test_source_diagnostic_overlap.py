import threading
import unittest
from concurrent.futures import ThreadPoolExecutor, Future
from unittest.mock import patch
import bob_mcp


class OverlapTests(unittest.TestCase):
    def test_join_in_flight_only_then_read_again(self):
        entered, joined = threading.Event(), threading.Event()
        class ObservedFuture(Future):
            def result(self, *args, **kwargs):
                joined.set()
                return super().result(*args, **kwargs)
        with patch.object(bob_mcp, 'Future', ObservedFuture), patch.object(
            bob_mcp, '_read_diagnostics_with_memory'
        ) as read, ThreadPoolExecutor(2) as pool:
            def snapshot(*_):
                entered.set()
                self.assertTrue(joined.wait(5))
                return {'areas': {}, 'readOnly': True}
            read.side_effect = snapshot
            def request():
                return bob_mcp._focused_diagnostics(snapshot, 'overview')
            first = pool.submit(request)
            self.assertTrue(entered.wait(5))
            second = pool.submit(request)
            self.assertEqual(first.result(), second.result())
            self.assertEqual(read.call_count, 1)
            request()
            self.assertEqual(read.call_count, 2)
