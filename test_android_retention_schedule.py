import unittest
from unittest.mock import patch

import android_image_retention
import handset_list_worker
import video_ocr


class RetentionScheduleTest(unittest.TestCase):
    def test_timeouts_back_off_and_imports_keep_running(self):
        now = 12000
        start = now
        sweeps = []

        class DatabaseTimeout(Exception):
            sqlstate = '57014'

        def sweep(connect, cursor):
            sweeps.append(now - start)
            if len(sweeps) <= 4:
                raise DatabaseTimeout()
            return {'removed': 0}

        def advance(seconds):
            nonlocal now
            now += seconds
            if len(sweeps) == 6:
                raise StopIteration

        with patch.object(handset_list_worker.time, 'monotonic', lambda: now), \
             patch.object(handset_list_worker.time, 'sleep', advance), \
             patch.object(handset_list_worker, 'tick') as imports, \
             patch.object(video_ocr, 'tick', return_value='idle'), \
             patch.object(android_image_retention, 'sweep_once', sweep), \
             patch('builtins.print'), self.assertRaises(StopIteration):
            handset_list_worker.loop(None)

        self.assertEqual(sweeps, [600, 1800, 4200, 7800, 11400, 12000])
        self.assertEqual(imports.call_count, 1201)
