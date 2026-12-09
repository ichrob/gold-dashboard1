import io
import os
import sys
import unittest
from contextlib import redirect_stdout
from types import SimpleNamespace
from unittest.mock import Mock, call, patch

import bob_issue_watchdog as watchdog


class WatchdogWorkflowStatusTests(unittest.TestCase):
    @patch.dict(
        os.environ,
        {
            "GITHUB_TOKEN": "test-token",
            "GITHUB_REPOSITORY": "ichrob/gold-dashboard1",
        },
        clear=True,
    )
    @patch.object(watchdog, "sync_issue", return_value="already-open")
    @patch.object(watchdog, "utc_now", return_value="2026-12-04T16:00:00+00:00")
    @patch.object(watchdog.time, "sleep")
    @patch.object(
        watchdog,
        "probe",
        side_effect=[
            watchdog.ProbeResult([], worker_recovery=[]),
            watchdog.ProbeResult([], worker_recovery=[]),
        ],
    )
    def test_missing_worker_projection_is_not_recovery(
        self, probe, sleep, utc_now, sync_issue
    ):
        mirror = SimpleNamespace(publish=Mock(return_value=0))
        with patch.dict(sys.modules, {"bob_problem_mirror": mirror}):
            self.assertEqual(watchdog.main(), 0)

        recovery = sync_issue.call_args.kwargs["recovery_codes"]
        self.assertTrue(watchdog.WORKER_CODES.isdisjoint(recovery))

    @patch.dict(
        os.environ,
        {
            "GITHUB_TOKEN": "test-token",
            "GITHUB_REPOSITORY": "ichrob/gold-dashboard1",
        },
        clear=True,
    )
    @patch.object(watchdog, "sync_issue", return_value="healthy")
    @patch.object(watchdog, "utc_now", return_value="2026-12-04T16:00:00+00:00")
    @patch.object(watchdog.time, "sleep")
    @patch.object(
        watchdog,
        "probe",
        side_effect=[
            watchdog.ProbeResult([], worker_recovery=["market-worker-stopped"]),
            watchdog.ProbeResult([], worker_recovery=["market-worker-stopped"]),
        ],
    )
    def test_two_explicit_worker_observations_allow_recovery(
        self, probe, sleep, utc_now, sync_issue
    ):
        mirror = SimpleNamespace(publish=Mock(return_value=0))
        with patch.dict(sys.modules, {"bob_problem_mirror": mirror}):
            self.assertEqual(watchdog.main(), 0)

        recovery = sync_issue.call_args.kwargs["recovery_codes"]
        self.assertIn("market-worker-stopped", recovery)

    def _worker_recovery_codes(self, observations):
        mirror = SimpleNamespace(publish=Mock(return_value=0))
        with patch.dict(
            os.environ,
            {
                "GITHUB_TOKEN": "test-token",
                "GITHUB_REPOSITORY": "ichrob/gold-dashboard1",
            },
            clear=True,
        ), patch.object(
            watchdog, "sync_issue", return_value="already-open"
        ) as sync_issue, patch.object(
            watchdog, "utc_now", return_value="2026-12-04T18:30:00+00:00"
        ), patch.object(
            watchdog.time, "sleep"
        ), patch.object(
            watchdog, "probe", side_effect=observations
        ), patch.dict(
            sys.modules, {"bob_problem_mirror": mirror}
        ):
            self.assertEqual(watchdog.main(), 0)
        return sync_issue.call_args.kwargs["recovery_codes"]

    def test_pending_worker_code_blocks_recovery_in_either_base_poll(self):
        code = "market-worker-stopped"
        for first_codes, second_codes in (
            ([code], []),
            ([], [code]),
            ([code], [code]),
        ):
            with self.subTest(first=first_codes, second=second_codes):
                recovery = self._worker_recovery_codes([
                    watchdog.ProbeResult(
                        first_codes, worker_recovery=[code]
                    ),
                    watchdog.ProbeResult(
                        second_codes, worker_recovery=[code]
                    ),
                ])
                self.assertNotIn(code, recovery)

    def test_third_product_poll_can_veto_worker_recovery(self):
        worker_code = "market-worker-stopped"
        product_code = "product-leverage-clock-missing"
        recovery = self._worker_recovery_codes([
            watchdog.ProbeResult(
                [product_code], worker_recovery=[worker_code]
            ),
            watchdog.ProbeResult(
                [product_code], worker_recovery=[worker_code]
            ),
            watchdog.ProbeResult(
                [product_code, worker_code], worker_recovery=[worker_code]
            ),
        ])
        self.assertNotIn(worker_code, recovery)

    @patch.dict(
        os.environ,
        {
            "GITHUB_TOKEN": "test-token",
            "GITHUB_REPOSITORY": "ichrob/gold-dashboard1",
        },
        clear=True,
    )
    @patch.object(watchdog, "sync_issue", return_value="already-open")
    @patch.object(watchdog, "utc_now", return_value="2026-10-21T09:15:58+00:00")
    @patch.object(watchdog.time, "sleep")
    @patch.object(
        watchdog,
        "probe",
        side_effect=[
            ["product-leverage-clock-missing"],
            ["product-leverage-clock-missing"],
            ["product-leverage-clock-missing"],
        ],
    )
    def test_reported_finding_does_not_fail_successful_workflow(
        self, probe, sleep, utc_now, sync_issue
    ):
        mirror = SimpleNamespace(publish=Mock(return_value=1))
        with patch.dict(sys.modules, {"bob_problem_mirror": mirror}):
            with redirect_stdout(io.StringIO()) as output:
                result = watchdog.main()

        self.assertEqual(result, 0)
        self.assertEqual(probe.call_count, 3)
        sleep.assert_has_calls([call(15), call(120)])
        sync_issue.assert_called_once()
        mirror.publish.assert_called_once()
        self.assertIn(
            "codes=product-leverage-clock-missing", output.getvalue()
        )
        self.assertIn("issue=already-open", output.getvalue())


    @patch.dict(
        os.environ,
        {
            "GITHUB_TOKEN": "test-token",
            "GITHUB_REPOSITORY": "ichrob/gold-dashboard1",
        },
        clear=True,
    )
    @patch.object(watchdog, "sync_issue", return_value="healthy")
    @patch.object(watchdog, "utc_now", return_value="2026-11-05T19:36:30+00:00")
    @patch.object(watchdog.time, "sleep")
    @patch.object(
        watchdog,
        "probe",
        side_effect=[
            ["product-quote-evidence-missing"],
            ["product-quote-evidence-missing"],
            [],
        ],
    )
    def test_product_gap_requires_delayed_third_confirmation(
        self, probe, sleep, utc_now, sync_issue
    ):
        mirror = SimpleNamespace(publish=Mock(return_value=0))
        with patch.dict(sys.modules, {"bob_problem_mirror": mirror}):
            result = watchdog.main()

        self.assertEqual(result, 0)
        self.assertEqual(probe.call_count, 3)
        sleep.assert_has_calls([call(15), call(120)])
        self.assertEqual(sync_issue.call_args.args[0], [])


    @patch.dict(
        os.environ,
        {
            "GITHUB_TOKEN": "test-token",
            "GITHUB_REPOSITORY": "ichrob/gold-dashboard1",
        },
        clear=True,
    )
    @patch.object(watchdog, "sync_issue", return_value="healthy")
    @patch.object(watchdog, "utc_now", return_value="2026-11-05T19:36:30+00:00")
    @patch.object(watchdog.time, "sleep")
    @patch.object(
        watchdog,
        "probe",
        side_effect=[[], ["scanner-unreachable"]],
    )
    def test_new_fault_requires_two_matching_polls(
        self, probe, sleep, utc_now, sync_issue
    ):
        mirror = SimpleNamespace(publish=Mock(return_value=0))
        with patch.dict(sys.modules, {"bob_problem_mirror": mirror}):
            result = watchdog.main()

        self.assertEqual(result, 0)
        self.assertEqual(probe.call_count, 2)
        sleep.assert_called_once_with(15)
        self.assertEqual(sync_issue.call_args.args[0], [])


if __name__ == "__main__":
    unittest.main()
