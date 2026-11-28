import unittest
from unittest.mock import Mock

from bob_aiven_opensearch_start_pilot import run_start_pilot

NONCE = "a" * 32
ENV = {"RENDER": "true", "BOB_OPENSEARCH_PLAN_CONFIRMED": "free",
       "BOB_OPENSEARCH_SYNTHETIC_PILOT_ENABLED": "1",
       "BOB_OPENSEARCH_SYNTHETIC_PILOT_ID": NONCE,
       "BOB_OPENSEARCH_SYNTHETIC_EXPIRES_UNIX": "1900"}


class StartPilotTests(unittest.TestCase):
    def test_disabled_or_invalid_never_runs(self):
        runner = Mock()
        for env in ({}, {**ENV, "RENDER": "false"},
                    {**ENV, "BOB_OPENSEARCH_PLAN_CONFIRMED": "paid"},
                    {**ENV, "BOB_OPENSEARCH_SYNTHETIC_PILOT_ID": "*"},
                    {**ENV, "BOB_OPENSEARCH_SYNTHETIC_EXPIRES_UNIX": "1901"},
                    {**ENV, "BOB_OPENSEARCH_SYNTHETIC_EXPIRES_UNIX": "1000"}):
            result = run_start_pilot(env, now=1000, runner=runner)
            self.assertEqual(result["cleanup"], "not-needed")
        runner.assert_not_called()

    def test_reuses_exact_nonce_and_retains_index(self):
        runner = Mock(return_value={"status": "synthetic-search-confirmed",
                                    "cleanup": "retained-for-controlled-cleanup"})
        for _ in range(2):
            result = run_start_pilot(ENV, now=1000, runner=runner)
            self.assertEqual(result["status"], "synthetic-search-confirmed")
            self.assertTrue(runner.call_args.kwargs["retain_index"])
            self.assertEqual(runner.call_args.kwargs["nonce_factory"](), NONCE)

    def test_exception_is_redacted(self):
        runner = Mock(side_effect=RuntimeError("fake secret"))
        self.assertEqual(run_start_pilot(ENV, now=1000, runner=runner),
                         {"status": "internal-error", "cleanup": "creation-uncertain"})
