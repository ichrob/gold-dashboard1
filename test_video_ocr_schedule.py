import unittest
from unittest.mock import patch

from video_ocr_schedule import Schedule, frames_changed


class ScheduleTests(unittest.TestCase):
    def setUp(self):
        frames_changed.clear()
        self.addCleanup(frames_changed.clear)

    @patch('video_ocr.tick', return_value='idle')
    @patch('video_ocr_schedule.time.monotonic', return_value=1000)
    def test_writes_restart_and_reconciliation(self, clock, tick):
        schedule = Schedule()
        self.assertEqual(schedule.check(None), 'idle')
        self.assertEqual(schedule.check(None), 'idle-no-sql')
        frames_changed.set()
        self.assertEqual(schedule.check(None), 'idle')
        clock.return_value += 900
        self.assertEqual(schedule.check(None), 'idle')
        self.assertEqual(Schedule().check(None), 'idle')
        self.assertEqual(tick.call_count, 4)

    def test_commit_during_scan_and_failure_do_not_hide_work(self):
        schedule = Schedule()
        def scanning(connect):
            frames_changed.set()
            return 'idle'
        with patch('video_ocr.tick', side_effect=scanning):
            self.assertEqual(schedule.check(None), 'idle')
        with patch('video_ocr.tick', side_effect=[OSError(), 'complete', 'idle']) as tick:
            with self.assertRaises(OSError):
                schedule.check(None)
            self.assertEqual(schedule.check(None), 'complete')
            self.assertEqual(schedule.check(None), 'idle')
            self.assertEqual(tick.call_count, 3)
