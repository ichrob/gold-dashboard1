import copy
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

from bob_review_bundle import build_bundle
from review_receipts import manifest


class BundleTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix="bob-review-test-")
        self.addCleanup(self.temp.cleanup)
        self.repo = Path(self.temp.name)
        self.git("init", "-q")
        self.git("config", "user.name", "Local test")
        self.git("config", "user.email", "test@example.invalid")
        (self.repo / "changed.py").write_text("unchanged = 1\nvalue = 'before'\n")
        (self.repo / "removed.py").write_text("gone = True\n")
        self.base = self.commit()
        (self.repo / "changed.py").write_text("unchanged = 1\nvalue = 'after'\nextra = 3\n")
        os.chmod(self.repo / "changed.py", 0o755)
        (self.repo / "removed.py").unlink()
        (self.repo / "new.py").write_text("raise RuntimeError('must not execute')\n")
        self.head = self.commit()
        repository = {"full_name": "ichrob/gold-dashboard1"}
        self.pr = {"state": "open", "draft": False,
                   "head": {"sha": self.head, "repo": repository},
                   "base": {"sha": self.base, "repo": repository, "ref": "main"},
                   "changed_files": 3, "additions": 3, "deletions": 2}

    def git(self, *args):
        return subprocess.check_output(["git", "-C", str(self.repo), *args], stderr=subprocess.DEVNULL).decode().strip()

    def commit(self):
        self.git("add", "-A")
        self.git("commit", "-qm", "fixture")
        return self.git("rev-parse", "HEAD")

    def test_complete_context_and_modes_are_bound_without_execution(self):
        bundle = build_bundle(self.pr, self.repo)
        context = {item["path"]: item for item in bundle["context"]["files"]}
        self.assertEqual(set(context), {"changed.py", "new.py", "removed.py"})
        self.assertEqual(context["changed.py"]["before"]["text"], "unchanged = 1\nvalue = 'before'\n")
        self.assertEqual(context["changed.py"]["after"]["mode"], "100755")
        self.assertIsNone(context["removed.py"]["after"])
        self.assertIsNone(context["new.py"]["before"])
        self.assertIn("must not execute", context["new.py"]["after"]["text"])
        self.assertEqual(bundle["context"]["head_tree"], self.git("rev-parse", self.head + "^{tree}"))
        self.assertEqual(bundle["patch_manifest"], manifest(bundle["coverage"]))
        self.assertFalse(bundle["approval"])
        self.assertFalse(bundle["ci_checked"])
        self.assertFalse(bundle["snapshot_authenticated"])
        self.assertFalse(bundle["reviewer_identity_verified"])
        self.assertEqual(bundle, build_bundle(self.pr, self.repo))

    def test_working_tree_is_ignored(self):
        expected = build_bundle(self.pr, self.repo)
        (self.repo / "changed.py").write_text("uncommitted = 'unrelated'\n")
        (self.repo / "new.py").unlink()
        self.assertEqual(build_bundle(self.pr, self.repo), expected)

    def test_omitted_file_or_incorrect_counts_fail(self):
        for key, value in (("changed_files", 2), ("additions", 4), ("deletions", 1)):
            with self.subTest(key=key), self.assertRaises(ValueError):
                pr = copy.deepcopy(self.pr)
                pr[key] = value
                build_bundle(pr, self.repo)

    def test_symlink_cannot_read_untracked_target(self):
        (self.repo / "new.py").unlink()
        (self.repo / "new.py").symlink_to("/outside-clone/private-data")
        self.pr["head"]["sha"] = self.commit()
        with self.assertRaisesRegex(ValueError, "unsupported-file-mode"):
            build_bundle(self.pr, self.repo)

    def test_private_unchanged_context_stops_bundle(self):
        # A value outside the changed hunk must not escape the privacy check.
        path = self.repo / "changed.py"
        path.write_text("password: example\n" + "same = 1\n" * 20 + "tail = 1\n")
        self.pr["base"]["sha"] = self.commit()
        path.write_text("password: example\n" + "same = 1\n" * 20 + "tail = 2\n")
        self.pr["head"]["sha"] = self.commit()
        self.pr.update(changed_files=1, additions=1, deletions=1)
        with self.assertRaisesRegex(ValueError, "private-full-file-context"):
            build_bundle(self.pr, self.repo)

    def test_mode_only_change_is_not_silently_omitted(self):
        self.pr["base"]["sha"] = self.head
        os.chmod(self.repo / "changed.py", 0o644)
        self.pr["head"]["sha"] = self.commit()
        self.pr.update(changed_files=1, additions=0, deletions=0)
        with self.assertRaisesRegex(ValueError, "unsupported-nontextual-change"):
            build_bundle(self.pr, self.repo)

    def test_stale_metadata_and_context_budget_fail(self):
        for change in ({"draft": True}, {"state": "closed"}):
            with self.subTest(change=change), self.assertRaises(ValueError):
                build_bundle({**self.pr, **change}, self.repo)
        (self.repo / "new.py").write_text("x = 1\n" * 40_000)
        self.pr["head"]["sha"] = self.commit()
        with self.assertRaisesRegex(ValueError, "context-budget"):
            build_bundle(self.pr, self.repo)

    def test_cli_creates_private_file_and_refuses_replacement(self):
        snapshot, output = self.repo / "pr.json", self.repo / "bundle.json"
        snapshot.write_text(json.dumps(self.pr))
        command = [sys.executable, str(Path(__file__).with_name("bob_review_bundle.py")),
                   "--pr-json", str(snapshot), "--repository", str(self.repo), "--output", str(output)]
        result = subprocess.run(command, capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stderr)
        original = output.read_bytes()
        self.assertFalse(json.loads(result.stdout)["approval"])
        self.assertEqual(output.stat().st_mode & 0o777, 0o600)
        again = subprocess.run(command, capture_output=True, text=True)
        self.assertEqual(again.returncode, 1)
        self.assertEqual(output.read_bytes(), original)


if __name__ == "__main__":
    unittest.main()
