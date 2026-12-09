"""Fail-closed scheduled post-deploy status; no external calls."""
import unittest
import os
import tempfile
import io
from contextlib import redirect_stdout
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import patch

from tools.bob_post_deploy_check import (
    classify,
    read_ci_evidence,
    render_neutral_evidence,
)

SHA = "a" * 40
OLD = "b" * 40
NOW = datetime(2026, 10, 23, 12, 0, tzinfo=timezone.utc)


def run(status="completed", conclusion="success", elapsed=60):
    instant = (NOW - timedelta(seconds=elapsed)).isoformat()
    return [{"head_sha": SHA, "event": "push", "name": "Bob CI",
             "status": status, "conclusion": conclusion,
             "created_at": instant, "updated_at": instant}]


class DeployClassificationTests(unittest.TestCase):
    def healthy(self):
        return {"status": "ok", "build": SHA}, {"ok": True, "build": SHA}

    def test_verified_requires_exact_main_sha_ci_and_both_services(self):
        a, b = self.healthy()
        self.assertEqual(classify(SHA, run(), a, b, NOW)["state"], "verified")
        self.assertEqual(classify(OLD, run(), a, b, NOW)["state"], "failed")

    def test_stale_render_commit_is_pending_then_failed(self):
        a, b = self.healthy()
        a["build"] = OLD
        self.assertEqual(classify(SHA, run(elapsed=60), a, b, NOW)["state"], "pending")
        self.assertEqual(classify(SHA, run(elapsed=3600), a, b, NOW)["state"], "failed")

    def test_unavailable_push_is_never_success(self):
        a, _ = self.healthy()
        self.assertEqual(classify(SHA, run(elapsed=3600), a, None, NOW)["state"], "failed")

    def test_no_ci_failure_unknown_ci_and_future_time_fail_closed(self):
        a, b = self.healthy()
        self.assertEqual(classify(SHA, [], a, b, NOW)["state"], "failed")
        self.assertEqual(classify(SHA, run(conclusion="failure", elapsed=3600), a, b, NOW)["state"], "failed")
        self.assertEqual(classify(SHA, run(elapsed=-3600), a, b, NOW)["state"], "failed")
        self.assertEqual(classify("short", run(), a, b, NOW)["state"], "failed")

    def test_missing_ci_is_pending_only_while_main_commit_is_in_grace(self):
        a, b = self.healthy()
        fresh = (NOW - timedelta(seconds=6)).isoformat()
        old = (NOW - timedelta(seconds=3600)).isoformat()
        future = (NOW + timedelta(seconds=3600)).isoformat()
        self.assertEqual(
            classify(SHA, [], a, b, NOW, main_created_at=fresh),
            {"state": "pending", "reason": "no-ci-evidence"})
        self.assertEqual(
            classify(SHA, [], a, b, NOW, main_created_at=old),
            {"state": "failed", "reason": "no-ci-evidence"})
        self.assertEqual(
            classify(SHA, [], a, b, NOW, main_created_at=future),
            {"state": "failed", "reason": "ci-time-in-future"})

    def test_running_ci_is_pending_only_within_bounded_period(self):
        a, b = self.healthy()
        self.assertEqual(classify(SHA, run(status="in_progress", conclusion=None), a, b, NOW)["state"], "pending")
        self.assertEqual(classify(SHA, run(status="in_progress", conclusion=None, elapsed=3600), a, b, NOW)["state"], "failed")

    def test_ci_evidence_request_is_bounded_below_response_cap(self):
        calls = []
        responses = [
            {"object": {"sha": SHA}},
            [{"sha": SHA, "commit": {"committer": {"date": NOW.isoformat()}}}],
            {"workflow_runs": run()},
        ]

        def fake_github_json(path):
            calls.append(path)
            return responses.pop(0)

        with patch("tools.bob_post_deploy_check.github_json", side_effect=fake_github_json):
            self.assertEqual(read_ci_evidence(), (SHA, NOW.isoformat(), run()))
        self.assertEqual(calls, [
            "/git/ref/heads/main",
            "/commits?sha=" + SHA + "&per_page=1",
            "/actions/workflows/ci.yml/runs?branch=main&event=push&per_page=5",
        ])

    def test_external_worker_only_diff_is_bounded_render_neutral_evidence(self):
        live = OLD
        scanner = {"status": "ok", "build": live}
        push = {"ok": True, "build": live}
        comparison = {
            "status": "ahead",
            "ahead_by": 2,
            "base_commit": {"sha": live},
            "merge_base_commit": {"sha": live},
            "commits": [{"sha": "1"}, {"sha": "2"}],
            "files": [
                {"filename": "ops/runtime-observer/worker.mjs", "status": "modified"},
                {"filename": "ops/runtime-observer/worker.test.mjs", "status": "modified"},
            ],
        }
        with patch("tools.bob_post_deploy_check.github_json", return_value=comparison):
            self.assertEqual(
                render_neutral_evidence(SHA, scanner, push),
                {"liveBuild": live, "commits": 2, "changedFiles": 2},
            )

    def test_android_only_skip_requires_marked_main_and_complete_kotlin_paths(self):
        path = "android_companion/app/src/main/java/ch/bob/MainActivity.kt"
        marked = {"sha": SHA, "commit": {"message": "Android menu [skip render]"}}
        file = {"status": "modified", "filename": path}
        cases = [
            (marked, [file], True),
            (marked, [file, {"filename": "android_telemetry.py"}], False),
            (marked, [{"filename": path, "status": "renamed", "previous_filename": "server.py"}], False),
            (marked, [{"filename": path, "status": "renamed"}], False),
            (marked, [{"filename": "android_companion/app/build.gradle.kts"}], False),
            ({"sha": OLD, "commit": marked["commit"]}, [file], False),
            ({"sha": SHA, "commit": {"message": "Ordinary release"}}, [file], False),
        ]
        for tip, files, expected in cases:
            compare = {"status": "ahead", "ahead_by": 1, "base_commit": {"sha": OLD},
                       "merge_base_commit": {"sha": OLD}, "commits": [tip], "files": files}
            with self.subTest(tip=tip, files=files), patch(
                "tools.bob_post_deploy_check.github_json", return_value=compare
            ):
                evidence = render_neutral_evidence(SHA, {"build": OLD, "status": "ok"},
                                                   {"build": OLD, "ok": True})
                self.assertEqual(evidence is not None, expected)

    def test_marked_mixed_external_and_android_scope(self):
        # Shape of the observed cumulative skip, including the externally
        # executed shared index. No provider receipt is fabricated.
        from tools.bob_post_deploy_check import RENDER_MARKED_PINNED_BLOBS
        scanner = {"status": "ok", "build": OLD}
        push = {"ok": True, "build": OLD}
        files = [
            {"filename": "android_companion/app/src/main/java/ch/bob/NativeResearchJob.kt",
             "status": "modified"},
            {"filename": "ops/source-state/worker.mjs", "status": "modified"},
            {"filename": "ops/oracle_a1_retry/worker.js", "status": "modified"},
            {"filename": "ops/aiven-read-check/worker.mjs", "status": "added"},
            {"filename": "ops/research-coverage/worker.mjs", "status": "modified"},
            {"filename": "ops/aiven-results/ingest.mjs", "status": "added"},
            {"filename": "ops/aiven-cache/worker.mjs", "status": "added"},
            {"filename": "ops/research-dispatch/worker.mjs", "status": "modified"},
            {"filename": "ops/runtime-observer/worker.mjs", "status": "modified"},
        ] + [
            {"filename": path, "status": "modified", "sha": digest}
            for path, digest in RENDER_MARKED_PINNED_BLOBS.items()
        ]
        comparison = {
            "status": "ahead", "ahead_by": 2,
            "base_commit": {"sha": OLD}, "merge_base_commit": {"sha": OLD},
            "commits": [{"sha": "c" * 40},
                        {"sha": SHA, "commit": {"message": "External release [skip render]"}}],
            "files": files,
        }
        def evidence(data):
            with patch("tools.bob_post_deploy_check.github_json", return_value=data):
                return render_neutral_evidence(SHA, scanner, push)
        self.assertEqual(evidence(comparison),
                         {"liveBuild": OLD, "commits": 2, "changedFiles": len(files)})
        for extra in (
            {"filename": "server.py", "status": "modified"},
            {"filename": "ops/aiven-cache/unknown.mjs", "status": "added"},
            {"filename": "ops/source-state/xaus.test.mjs", "status": "renamed",
             "previous_filename": "push_server.py"},
            {"filename": "ops/source-state/xaus.test.mjs", "status": "renamed",
             "previous_filename": "history_turso_index.py"},
            {"filename": "ops/source-state/xaus.test.mjs", "status": "renamed"},
            {"filename": "ops/source-state/xaus.test.mjs", "status": []},
            files[0],
        ):
            with self.subTest(extra=extra):
                self.assertIsNone(evidence({**comparison, "files": files + [extra]}))
        for bad in (
            {**files[-1], "sha": "0" * 40},
            {**files[-1], "sha": None},
            {**files[-1], "status": "removed"},
        ):
            with self.subTest(bad=bad):
                self.assertIsNone(evidence({**comparison, "files": files[:-1] + [bad]}))
        self.assertIsNone(evidence({**comparison, "commits": [
            {"sha": "c" * 40, "commit": {"message": "Earlier [skip render]"}},
            {"sha": SHA, "commit": {"message": "Unmarked main"}},
        ]}))

    def test_render_neutral_evidence_fails_closed_for_incomplete_or_server_diff(self):
        live = OLD
        scanner = {"status": "ok", "build": live}
        push = {"ok": True, "build": live}
        base = {
            "status": "ahead",
            "ahead_by": 1,
            "base_commit": {"sha": live},
            "merge_base_commit": {"sha": live},
            "commits": [{"sha": "1"}],
            "files": [{"filename": "server.py", "status": "modified"}],
        }
        for value in [
            base,
            {**base, "files": [{"filename": "ops/runtime-observer/new.mjs",
                                "previous_filename": "server.py", "status": "renamed"}]},
            {**base, "files": [{"filename": "ops/runtime-observer/x"}] * 300},
            {**base, "commits": []},
            {**base, "merge_base_commit": {"sha": "c" * 40}},
        ]:
            with self.subTest(value=value), \
                 patch("tools.bob_post_deploy_check.github_json", return_value=value):
                self.assertIsNone(render_neutral_evidence(SHA, scanner, push))
        with patch("tools.bob_post_deploy_check.github_json",
                   side_effect=RuntimeError("unavailable")):
            self.assertIsNone(render_neutral_evidence(SHA, scanner, push))
        self.assertIsNone(render_neutral_evidence(
            SHA, scanner, {"ok": True, "build": "c" * 40}))

    def test_finished_failed_ci_never_becomes_pending_in_grace_period(self):
        a, b = self.healthy()
        self.assertEqual(classify(SHA, run(conclusion="failure", elapsed=1), a, b, NOW)["state"], "failed")

    def test_actions_pending_is_explicit_and_never_runs_deployed_regressions(self):
        import tools.bob_post_deploy_check as check
        for state, cli_exit, action_exit in (
                ("verified",0,0),("not-required",0,0),("pending",2,0),("failed",1,1)):
            with self.subTest(state=state), tempfile.TemporaryDirectory() as directory:
                output = Path(directory)/"output"
                summary = Path(directory)/"summary"
                with patch.object(check, "read_ci_evidence", return_value=(SHA, NOW.isoformat(), run())), \
                     patch.object(check, "read_health", return_value={}), \
                     patch.object(check, "classify", return_value={"state":state,"reason":"fixture"}), \
                     patch.dict(os.environ, {"GITHUB_OUTPUT":str(output), "GITHUB_STEP_SUMMARY":str(summary)}), \
                     redirect_stdout(io.StringIO()):
                    self.assertEqual(check.run(), cli_exit)
                    self.assertFalse(output.exists())
                    self.assertEqual(check.run(github_actions=True), action_exit)
                self.assertEqual(output.read_text(), "state="+state+"\n")
                self.assertIn("Status: **"+state+"**", summary.read_text())
        yml=(Path(__file__).resolve().parent/".github/workflows/bob-post-deploy-verification.yml").read_text()
        self.assertIn("id: observation", yml)
        self.assertEqual(yml.count("if: steps.observation.outputs.state == 'verified'"), 2)
        self.assertNotIn("continue-on-error", yml)

    def test_no_push_trigger_or_broker_access_in_separate_workflow(self):
        yml=(Path(__file__).resolve().parent/".github/workflows/bob-post-deploy-verification.yml").read_text()
        self.assertIn("workflow_dispatch:", yml)
        self.assertIn("schedule:", yml)
        self.assertNotIn("\n  push:", yml)
        self.assertNotIn("\n  workflow_run:", yml)
        self.assertIn("python -m tools.bob_post_deploy_check", yml)
        self.assertNotIn("secrets.PUSH_SERVICE_TOKEN", yml)


if __name__ == "__main__":
    unittest.main()

