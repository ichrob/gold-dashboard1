import unittest
from unittest.mock import Mock

from bob_aiven_opensearch_start_pilot import run_start_pilot, run_start_inspection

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


class StartInspectionTests(unittest.TestCase):
    def setUp(self):
        self.env = {**ENV, "BOB_OPENSEARCH_SYNTHETIC_PILOT_ENABLED": "0",
                    "BOB_OPENSEARCH_SYNTHETIC_INSPECT_ENABLED": "1",
                    "BOB_OPENSEARCH_SYNTHETIC_INSPECT_EXPIRES_UNIX": "1900"}

    def test_disabled_or_expired_or_active_writer_never_connects(self):
        inspector = Mock()
        for env in ({}, {**self.env, "BOB_OPENSEARCH_SYNTHETIC_PILOT_ENABLED": "1"},
                    {**self.env, "BOB_OPENSEARCH_PLAN_CONFIRMED": "paid"},
                    {**self.env, "BOB_OPENSEARCH_SYNTHETIC_INSPECT_EXPIRES_UNIX": "1901"},
                    {**self.env, "BOB_OPENSEARCH_SYNTHETIC_INSPECT_EXPIRES_UNIX": "1000"},
                    {**self.env, "BOB_OPENSEARCH_SYNTHETIC_PILOT_ID": "*"}):
            self.assertNotEqual(run_start_inspection(env, now=1000, inspector=inspector),
                                "synthetic-contents-confirmed")
        inspector.assert_not_called()

    def test_verified_result_and_redacted_errors(self):
        inspector = Mock(return_value="synthetic-contents-confirmed")
        self.assertEqual(run_start_inspection(self.env, now=1000, inspector=inspector),
                         "synthetic-contents-confirmed")
        inspector.assert_called_once_with(self.env)
        inspector.return_value = "private-unexpected-text"
        self.assertEqual(run_start_inspection(self.env, now=1000, inspector=inspector),
                         "inspection-not-confirmed")
        inspector.side_effect = RuntimeError("private-secret")
        self.assertEqual(run_start_inspection(self.env, now=1000, inspector=inspector),
                         "inspection-not-confirmed")
