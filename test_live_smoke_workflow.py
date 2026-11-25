from pathlib import Path
import unittest


WORKFLOW = Path(__file__).parent / ".github/workflows/bob-live-smoke.yml"


class LiveSmokeWorkflowTests(unittest.TestCase):
    def setUp(self):
        self.source = WORKFLOW.read_text(encoding="utf-8")

    def test_exact_build_wait_runs_after_successful_main_ci(self):
        self.assertIn("workflow_run:", self.source)
        self.assertIn("workflows: ['Bob CI']", self.source)
        self.assertIn("github.event.workflow_run.conclusion == 'success'", self.source)
        self.assertIn("github.event.workflow_run.event == 'push'", self.source)
        self.assertIn("github.event.workflow_run.head_branch == 'main'", self.source)
        self.assertIn(
            "EXPECTED_BUILD: ${{ github.event.workflow_run.head_sha }}",
            self.source,
        )
        self.assertNotIn("\n  push:\n", self.source)

    def test_exact_ready_build_is_required(self):
        self.assertIn('[ "$status" = "ok" ]', self.source)
        self.assertIn('[ "$ready" = "true" ]', self.source)
        self.assertIn('[ "$build" = "$EXPECTED_BUILD" ]', self.source)

    def test_rollout_wait_is_bounded_and_old_fixed_sleep_is_gone(self):
        self.assertIn("for attempt in $(seq 1 20)", self.source)
        self.assertIn('[ "$attempt" -lt 20 ]', self.source)
        self.assertIn("sleep 30", self.source)
        self.assertNotIn("run: sleep 90", self.source)

    def test_non_workflow_run_health_check_still_fails_closed(self):
        self.assertIn("if: github.event_name != 'workflow_run'", self.source)
        self.assertIn('value.get("status") != "ok"', self.source)
        self.assertIn('value.get("ready") is not True', self.source)

    def test_protected_shell_retries_without_weakening_auth_contract(self):
        shell_check = self.source.split("shell_ok=0", 1)[1]
        self.assertIn("for n in 1 2 3 4; do", shell_check)
        self.assertIn('[ "$code" = "303" ]', shell_check)
        self.assertIn("grep -Eiq '^Location: /login'", shell_check)
        self.assertIn('test "$shell_ok" = "1"', shell_check)
        self.assertIn("status=${code:-curl-error}", shell_check)
        self.assertNotIn('test "$code" = "200"', shell_check)


if __name__ == "__main__":
    unittest.main()
