from pathlib import Path
import unittest


WORKFLOW = Path(__file__).parent / ".github/workflows/bob-live-smoke.yml"


class LiveSmokeWorkflowTests(unittest.TestCase):
    def setUp(self):
        self.source = WORKFLOW.read_text(encoding="utf-8")

    def test_automatic_smoke_only_runs_after_independent_exact_verification(self):
        verification = WORKFLOW.with_name("bob-post-deploy-verification.yml").read_text()
        self.assertNotIn("\n  workflow_run:", self.source)
        self.assertNotIn("\n  push:", self.source)
        self.assertIn("\n  workflow_call:", self.source)
        self.assertIn("state: ${{ steps.observation.outputs.state }}", verification)
        self.assertIn("needs: verify-deployed-main", verification)
        self.assertIn("if: needs.verify-deployed-main.outputs.state == 'verified'", verification)
        self.assertIn("uses: ./.github/workflows/bob-live-smoke.yml", verification)
        self.assertNotIn("EXPECTED_BUILD", self.source)

    def test_readiness_and_api_authentication_remain_required(self):
        self.assertIn('test "$code" = "401"', self.source)
        self.assertIn('grep -q "Authentication required"', self.source)
        self.assertIn("reconcileBrokerDisplay", self.source)
        self.assertIn("root.BobManualTop3=api", self.source)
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
