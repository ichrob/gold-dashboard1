import copy
import unittest
from review_ci_gate import verify_ci, REPO, WORKFLOWS

H, B = "a" * 40, "b" * 40


def fixture():
    p = {"head_sha": H, "base_sha": B, "state": "open", "draft": False,
         "base": "main", "head_repo_full_name": REPO, "number": 123}
    c = {"base_commit": {"sha": B}, "head": H, "behind_by": 0,
         "merge_base_commit": {"sha": B}, "status": "ahead"}
    runs = [{"workflow_id": i, "id": n, "path": path, "event": "pull_request",
             "head_sha": H, "head_repository": {"full_name": REPO},
             "repository": {"full_name": REPO}, "status": "completed",
             "conclusion": "success", "pull_requests": [{"number": 123,
                 "head": {"sha": H}, "base": {"sha": B}}], "run_attempt": 1,
             "run_started_at": "2026-12-04T11:00:00Z", "updated_at": "2026-12-04T11:01:00Z"}
            for n, (i, path) in enumerate(WORKFLOWS.items(), 1)]
    return p, c, runs


class Gate(unittest.TestCase):
    def check(self, p, c, r, **kw):
        return verify_ci(p, c, r, current_main=kw.get("main", B),
                         inventory_complete=kw.get("complete", True))

    def test_success_never_approves(self):
        r = self.check(*fixture())
        self.assertTrue(r["ci_bound"])
        self.assertFalse(r["approval"])

    def test_stale_main_and_unintegrated(self):
        p, c, r = fixture()
        with self.assertRaises(ValueError):
            self.check(p, c, r, main="c" * 40)
        c["behind_by"] = 1
        with self.assertRaises(ValueError):
            self.check(p, c, r)

    def test_missing_or_incomplete(self):
        p, c, r = fixture()
        with self.assertRaises(ValueError):
            self.check(p, c, r[:1])
        with self.assertRaises(ValueError):
            self.check(p, c, r, complete=False)

    def test_newer_failure_blocks_old_success(self):
        p, c, r = fixture()
        newer = copy.deepcopy(r[0])
        newer.update(id=99, conclusion="failure", run_started_at="2026-12-04T12:00:00Z", updated_at="2026-12-04T12:01:00Z")
        with self.assertRaises(ValueError):
            self.check(p, c, r + [newer])

    def test_run_identity_and_revision(self):
        for k, v in (("path", "other.yml"), ("event", "workflow_dispatch"),
                     ("head_sha", B), ("head_repository", {"full_name": "other/repo"})):
            with self.subTest(k=k), self.assertRaises(ValueError):
                p, c, r = fixture()
                r[0][k] = v
                self.check(p, c, r)
        p, c, r = fixture()
        r[0]["pull_requests"][0]["base"]["sha"] = H
        with self.assertRaises(ValueError):
            self.check(p, c, r)

    def test_draft_and_fork(self):
        for k, v in (("draft", True), ("head_repo_full_name", "fork/repo")):
            with self.subTest(k=k), self.assertRaises(ValueError):
                p, c, r = fixture()
                p[k] = v
                self.check(p, c, r)

    def test_older_id_rerun_fails_after_newer_id_success(self):
        p, c, r = fixture()
        newer = copy.deepcopy(r[0])
        newer.update(id=99)
        r[0].update(run_attempt=2, conclusion="failure", run_started_at="2026-12-04T12:00:00Z", updated_at="2026-12-04T12:01:00Z")
        with self.assertRaises(ValueError):
            self.check(p, c, r + [newer])

    def test_active_attempt_blocks_success(self):
        p, c, r = fixture()
        newer = copy.deepcopy(r[0])
        newer.update(id=99)
        r[0].update(run_attempt=2, status="in_progress", conclusion=None)
        with self.assertRaises(ValueError):
            self.check(p, c, r + [newer])

    def test_tied_attempt_times_fail_closed(self):
        p, c, r = fixture()
        other = copy.deepcopy(r[0])
        other.update(id=99, conclusion="failure")
        with self.assertRaises(ValueError):
            self.check(p, c, r + [other])

    def test_invalid_attempt_metadata(self):
        for k, v in (("run_attempt", True), ("run_started_at", None), ("updated_at", "2026-12-04T10:00:00Z")):
            with self.subTest(k=k), self.assertRaises(ValueError):
                p, c, r = fixture()
                r[0][k] = v
                self.check(p, c, r)
