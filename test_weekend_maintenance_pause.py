"""No real worker, sleep or database is used in these tests."""
import unittest
from datetime import datetime, timezone
from unittest.mock import Mock

from weekend_maintenance_pause import pause_seconds, start_evaluations


class WeekendMaintenancePauseTests(unittest.TestCase):
    def setUp(self):
        self.now = datetime(2026, 11, 28, 19, 0, tzinfo=timezone.utc).timestamp()
        self.env = {"BOB_WEEKEND_MAINTENANCE_UNTIL_UNIX": str(int(self.now + 1200))}

    def test_only_bounded_weekend_deadline(self):
        self.assertEqual(pause_seconds(self.env, self.now), 1200)
        self.assertEqual(pause_seconds({"BOB_WEEKEND_MAINTENANCE_UNTIL_UNIX": str(int(self.now+2700))}, self.now), 2700)
        self.assertEqual(pause_seconds(self.env, self.now + 600), 600)
        self.assertEqual(pause_seconds(self.env, self.now + 1200), 0)
        for value in ("", "no", "-1", str(int(self.now + 2701))):
            self.assertEqual(pause_seconds(
                {"BOB_WEEKEND_MAINTENANCE_UNTIL_UNIX": value}, self.now), 0)

    def test_never_pauses_weekday_or_crosses_monday(self):
        for now in (
            datetime(2026, 11, 27, 19, 0, tzinfo=timezone.utc).timestamp(),
            datetime(2026, 11, 29, 22, 50, tzinfo=timezone.utc).timestamp(),
        ):
            self.assertEqual(pause_seconds(
                {"BOB_WEEKEND_MAINTENANCE_UNTIL_UNIX": str(int(now + 1200))},
                now), 0)

    def test_normal_start_does_not_spawn_thread(self):
        starters = [Mock(), Mock()]
        factory = Mock()
        self.assertEqual(start_evaluations(starters, env={}, now=self.now,
                                          thread_factory=factory), "normal")
        factory.assert_not_called()
        for start in starters:
            start.assert_called_once_with()

    def test_pause_then_resume_each_worker(self):
        starters = [Mock(), Mock(side_effect=RuntimeError("test")), Mock(), Mock()]
        factory = Mock()
        wait = Mock()
        self.assertEqual(start_evaluations(starters, env=self.env, now=self.now,
                                          thread_factory=factory, wait=wait), "paused")
        for start in starters:
            start.assert_not_called()
        factory.return_value.start.assert_called_once_with()
        factory.call_args.kwargs["target"]()
        wait.assert_called_once_with(1200)
        for start in starters:
            start.assert_called_once_with()

    def test_thread_failure_falls_back_to_normal_start(self):
        starters = [Mock(), Mock()]
        factory = Mock()
        factory.return_value.start.side_effect = RuntimeError("test")
        self.assertEqual(start_evaluations(starters, env=self.env, now=self.now,
                                          thread_factory=factory), "normal")
        for start in starters:
            start.assert_called_once_with()


if __name__ == "__main__":
    unittest.main()
