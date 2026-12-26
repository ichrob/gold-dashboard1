import unittest
from pathlib import Path


class SelfHealingWorkflowTriggerTests(unittest.TestCase):
    def test_successful_main_ci_triggers_delayed_existing_watchdog(self):
        workflow = Path(".github/workflows/bob-self-healing.yml").read_text(
            encoding="utf-8"
        )

        self.assertIn("  workflow_run:\n", workflow)
        self.assertIn('    workflows: ["Bob CI"]\n', workflow)
        self.assertIn("    types: [completed]\n", workflow)
        self.assertIn("    branches: [main]\n", workflow)
        self.assertIn(
            "github.event.workflow_run.conclusion == 'success'", workflow
        )
        self.assertIn("      - name: Wait for checksPass Render rollout\n", workflow)
        self.assertIn("        run: sleep 120\n", workflow)
        self.assertEqual(
            workflow.count("name: Bob independent self-healing escalation"), 1
        )
        self.assertIn("  schedule:\n", workflow)
        self.assertIn("  workflow_dispatch:\n", workflow)

    def test_github_only_publication_guard_preserves_regular_monitoring(self):
        workflow = Path(".github/workflows/bob-self-healing.yml").read_text(
            encoding="utf-8"
        )
        guard, monitor = workflow.split("  monitor:", 1)
        title = "Bob KI-Handoff #2656 GitHub-only [skip render]"
        self.assertIn("github.event_name == 'push' && (startsWith", guard)
        self.assertIn("github.event_name == 'workflow_run' && github.event.workflow_run.conclusion == 'success'", guard)
        self.assertEqual(guard.count(title), 3)
        self.assertEqual(guard.count("Bob KI-Handoff #2656 diagnostics GitHub-only [skip render]"), 3)
        self.assertEqual(guard.count("Bob Watchdog #2656 clock evidence GitHub-only [skip render]"), 3)
        self.assertIn("fetch-depth: 2", guard)
        self.assertIn("persist-credentials: false", guard)
        self.assertNotIn("onrender.com", guard)
        self.assertNotIn("python bob_issue_watchdog.py", guard)
        self.assertIn("needs: publication-guard", monitor)
        self.assertIn("always() && !cancelled() && needs.publication-guard.result == 'skipped'", monitor)
        self.assertIn("python bob_issue_watchdog.py", monitor)

    def test_android_2724_publication_guard_exact_scope_only(self):
        import subprocess
        import tempfile

        workflow = Path(".github/workflows/bob-self-healing.yml").read_text(encoding="utf-8")
        guard, monitor = workflow.split("  monitor:", 1)
        title = "Bob Handy: lokale Diagnose #2724 GitHub-only [skip render]"
        self.assertEqual(guard.count(title), 3)
        self.assertNotIn(title, monitor)
        self.assertIn("needs.publication-guard.result == 'skipped'", monitor)
        shell = guard.split("      - name: Verify GitHub-only squash scope", 1)[1]
        shell = "\n".join(line[10:] for line in shell.split("        run: |\n", 1)[1].splitlines()) + "\n"
        paths = [
            ".github/workflows/bob-self-healing.yml",
            "android_companion/app/src/androidTest/java/ch/bob/degirocompanion/LocalToolsDiagnosticsDeviceTest.kt",
            "android_companion/app/src/main/java/ch/bob/degirocompanion/LocalAutomationToolsActivity.kt",
            "android_companion/app/src/main/java/ch/bob/degirocompanion/LocalToolsDiagnostics.kt",
            "android_companion/app/src/main/java/ch/bob/degirocompanion/LocalToolsDiagnosticsPolicy.kt",
            "android_companion/app/src/main/res/values/bob_tools_ids.xml",
            "android_companion/app/src/test/java/ch/bob/degirocompanion/LocalToolsDiagnosticsPolicyTest.kt",
            "docs/bob_android_tools_live.md",
            "test_self_healing_workflow.py",
        ]
        for bad in (None, "extra", "missing", "wrong-title"):
            with self.subTest(bad=bad), tempfile.TemporaryDirectory() as tmp:
                def git(*args):
                    return subprocess.run(["git", *args], cwd=tmp, check=True,
                                          capture_output=True, text=True)
                git("init", "-q")
                git("config", "user.email", "test@example.invalid")
                git("config", "user.name", "synthetic")
                git("commit", "--allow-empty", "-qm", "base")
                selected = paths[:-1] if bad == "missing" else paths
                for name in selected + (["server.py"] if bad == "extra" else []):
                    path = Path(tmp) / name
                    path.parent.mkdir(parents=True, exist_ok=True)
                    path.write_text("synthetic", encoding="utf-8")
                git("add", ".")
                git("commit", "-qm", title + " extra" if bad == "wrong-title" else title)
                result = subprocess.run(["bash", "-c", shell], cwd=tmp,
                                        capture_output=True, text=True)
                self.assertEqual(result.returncode == 0, bad is None)
                self.assertEqual("BOB_ANDROID_2724_GITHUB_ONLY_SCOPE_VERIFIED" in result.stdout,
                                 bad is None)

    def test_android_workshop_publication_guard_exact_scope_only(self):
        import subprocess
        import tempfile

        workflow = Path(".github/workflows/bob-self-healing.yml").read_text(encoding="utf-8")
        guard, monitor = workflow.split("  monitor:", 1)
        title = "Bob Handy: lokale Testwerkstatt GitHub-only [skip render]"
        self.assertEqual(guard.count(title), 3)
        self.assertNotIn(title, monitor)
        self.assertIn("needs.publication-guard.result == 'skipped'", monitor)
        shell = guard.split("      - name: Verify GitHub-only squash scope", 1)[1]
        shell = "\n".join(line[10:] for line in shell.split("        run: |\n", 1)[1].splitlines()) + "\n"
        paths = [
            '.github/workflows/bob-self-healing.yml',
            'android_companion/app/src/androidTest/java/ch/bob/degirocompanion/LocalToolsDiagnosticsDeviceTest.kt',
            'android_companion/app/src/main/java/ch/bob/degirocompanion/LocalAutomationToolsActivity.kt',
            'android_companion/app/src/main/java/ch/bob/degirocompanion/LocalWorkshopFixture.kt',
            'android_companion/app/src/main/java/ch/bob/degirocompanion/LocalWorkshopPolicy.kt',
            'android_companion/app/src/main/java/ch/bob/degirocompanion/LocalWorkshopStore.kt',
            'android_companion/app/src/main/res/values/bob_tools_ids.xml',
            'android_companion/app/src/test/java/ch/bob/degirocompanion/LocalToolsDiagnosticsPolicyTest.kt',
            'android_companion/app/src/test/java/ch/bob/degirocompanion/LocalWorkshopPolicyTest.kt',
            'docs/bob_android_tools_live.md',
            'test_self_healing_workflow.py',
        ]
        for bad in (None, "extra", "missing", "wrong-title"):
            with self.subTest(bad=bad), tempfile.TemporaryDirectory() as tmp:
                def git(*args):
                    return subprocess.run(["git", *args], cwd=tmp, check=True,
                                          capture_output=True, text=True)
                git("init", "-q")
                git("config", "user.email", "test@example.invalid")
                git("config", "user.name", "synthetic")
                git("commit", "--allow-empty", "-qm", "base")
                selected = paths[:-1] if bad == "missing" else paths
                for name in selected + (["server.py"] if bad == "extra" else []):
                    path = Path(tmp) / name
                    path.parent.mkdir(parents=True, exist_ok=True)
                    path.write_text("synthetic", encoding="utf-8")
                git("add", ".")
                git("commit", "-qm", title + " extra" if bad == "wrong-title" else title)
                result = subprocess.run(["bash", "-c", shell], cwd=tmp,
                                        capture_output=True, text=True)
                self.assertEqual(result.returncode == 0, bad is None)
                self.assertEqual("BOB_ANDROID_WORKSHOP_GITHUB_ONLY_SCOPE_VERIFIED" in result.stdout,
                                 bad is None)

    def test_publication_guard_uses_exact_parent_and_changed_paths(self):
        import subprocess
        import tempfile

        workflow = Path(".github/workflows/bob-self-healing.yml").read_text(
            encoding="utf-8"
        )
        shell = workflow.split("      - name: Verify GitHub-only squash scope", 1)[1].split("  monitor:", 1)[0]
        shell = "\n".join(line[10:] for line in shell.split("        run: |\n", 1)[1].splitlines()) + "\n"
        title = "Bob KI-Handoff #2656 GitHub-only [skip render]"
        paths = [
            ".github/workflows/bob-self-healing.yml",
            "bob_ai_coordination.py",
            "test_bob_ai_coordination.py",
            "test_self_healing_workflow.py",
        ]
        for bad in (None, "extra", "wrong-title", "missing", "diagnostics", "clock", "clock-wrong-scope"):
            with self.subTest(bad=bad), tempfile.TemporaryDirectory() as tmp:
                def git(*args):
                    return subprocess.run(["git", *args], cwd=tmp, check=True,
                                          capture_output=True, text=True)
                git("init", "-q")
                git("config", "user.email", "test@example.invalid")
                git("config", "user.name", "synthetic")
                git("commit", "--allow-empty", "-qm", "base")
                selected = paths[:-1] if bad == "missing" else paths
                if bad == "clock":
                    selected = [paths[0], "ops/cloudflare-watchdog/worker.mjs",
                                "ops/cloudflare-watchdog/worker.test.mjs", paths[-1]]
                for name in selected + (["server.py"] if bad == "extra" else []):
                    path = Path(tmp) / name
                    path.parent.mkdir(parents=True, exist_ok=True)
                    path.write_text("synthetic", encoding="utf-8")
                git("add", ".")
                git("commit", "-qm", title + " extra" if bad == "wrong-title" else
                    "Bob KI-Handoff #2656 diagnostics GitHub-only [skip render]" if bad == "diagnostics" else
                    "Bob Watchdog #2656 clock evidence GitHub-only [skip render]" if bad in ("clock", "clock-wrong-scope") else title)
                result = subprocess.run(["bash", "-c", shell], cwd=tmp,
                                        capture_output=True, text=True)
                self.assertEqual(result.returncode == 0, bad in (None, "diagnostics", "clock"))
                self.assertEqual("BOB_2656_GITHUB_ONLY_SCOPE_VERIFIED" in result.stdout, bad in (None, "diagnostics", "clock"))


if __name__ == "__main__":
    unittest.main()
