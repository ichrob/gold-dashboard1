import hashlib
import json
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch
import zipfile

from tools.bob_developer_release import ASSETS, CONSOLE_FILES, VARIANTS, package, verify


class DeveloperReleaseTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.repo = self.root / "repo"
        self.repo.mkdir()
        self.git("init", "-q")
        for name in CONSOLE_FILES:
            path = self.repo / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text("committed " + name, encoding="utf-8")
        self.git("add", ".")
        self.git("-c", "user.name=Release test", "-c", "user.email=test@example.invalid",
                 "commit", "-qm", "Fixture")
        self.sha = self.git("rev-parse", "HEAD").strip()
        self.apk = self.root / "fixture.apk"
        self.apk.write_bytes(b"signature-is-checked-by-separate-Android-CI")

    def git(self, *args):
        return subprocess.check_output(["git", "-C", str(self.repo), *args], text=True)

    def refresh_archive_checksums(self, output):
        manifest = json.loads((output / "BUILD.json").read_text())
        data = (output / ASSETS[0]).read_bytes()
        manifest["files"][ASSETS[0]] = {
            "sha256": hashlib.sha256(data).hexdigest(), "bytes": len(data)}
        (output / "BUILD.json").write_text(json.dumps(manifest))
        (output / "SHA256SUMS.txt").write_text("".join(
            hashlib.sha256((output / name).read_bytes()).hexdigest() + "  " + name + "\n"
            for name in (*ASSETS, "BUILD.json")))

    def test_only_exact_committed_console_files_and_matching_digests_are_published(self):
        (self.repo / CONSOLE_FILES[0]).write_text("uncommitted content")
        (self.repo / "bob-entwickler/private.sqlite3").write_bytes(b"private fixture")
        (self.repo / "bob-entwickler/activity.sqlite3").write_bytes(b"private journal")
        output = self.root / "release"
        package(self.repo, output, self.apk, self.sha)
        with zipfile.ZipFile(output / "Bob-Entwickler-KI-Zentrale.zip") as archive:
            self.assertEqual({n for n in archive.namelist() if not n.endswith("/")},
                             set(CONSOLE_FILES))
            self.assertEqual(archive.read(CONSOLE_FILES[0]),
                             ("committed " + CONSOLE_FILES[0]).encode())
            self.assertEqual(archive.read("bob-entwickler/activity.py"),
                             b"committed bob-entwickler/activity.py")
            self.assertNotIn("bob-entwickler/activity.sqlite3", archive.namelist())
        manifest = json.loads((output / "BUILD.json").read_text())
        self.assertEqual(manifest["sourceSha"], self.sha)
        self.assertIs(manifest["deviceVerified"], False)
        for name, record in manifest["files"].items():
            data = (output / name).read_bytes()
            self.assertEqual(record, {"sha256": hashlib.sha256(data).hexdigest(),
                                      "bytes": len(data)})
        for line in (output / "SHA256SUMS.txt").read_text().splitlines():
            digest, name = line.split("  ")
            self.assertEqual(hashlib.sha256((output / name).read_bytes()).hexdigest(), digest)

    def test_unknown_or_different_revision_cannot_be_released(self):
        for revision in ("main", "0" * 40, "../HEAD", None):
            with self.subTest(revision=revision), self.assertRaises(ValueError):
                package(self.repo, self.root / "rejected", self.apk, revision)
        self.assertFalse((self.root / "rejected").exists())

    def test_missing_apk_cannot_create_partial_release(self):
        with self.assertRaises(ValueError):
            package(self.repo, self.root / "rejected", self.root / "missing.apk", self.sha)
        self.assertFalse((self.root / "rejected").exists())

    def test_downloaded_asset_corruption_fails_without_replacing_existing_files(self):
        output = self.root / "release"
        package(self.repo, output, self.apk, self.sha)
        path = output / ASSETS[1]
        path.write_bytes(b"corrupted download")
        with self.assertRaisesRegex(ValueError, "differs from its manifest"):
            verify(self.repo, output, self.sha)
        self.assertEqual(path.read_bytes(), b"corrupted download")

    def test_self_consistent_archive_from_wrong_source_is_rejected(self):
        output = self.root / "release"
        package(self.repo, output, self.apk, self.sha)
        with zipfile.ZipFile(output / ASSETS[0], "w") as archive:
            for name in CONSOLE_FILES:
                archive.writestr(name, "different source")
        self.refresh_archive_checksums(output)
        with self.assertRaisesRegex(ValueError, "committed source"):
            verify(self.repo, output, self.sha)

    def test_current_source_cannot_omit_activity_even_with_matching_checksums(self):
        output = self.root / "release"
        package(self.repo, output, self.apk, self.sha)
        with zipfile.ZipFile(output / ASSETS[0], "w") as archive:
            for name in CONSOLE_FILES:
                if name != "bob-entwickler/activity.py":
                    archive.writestr(name, "committed " + name)
        self.refresh_archive_checksums(output)
        with self.assertRaisesRegex(ValueError, "Unexpected console archive contents"):
            verify(self.repo, output, self.sha)

    def test_historical_five_file_release_uses_git_source_not_working_activity(self):
        activity = "bob-entwickler/activity.py"
        self.git("rm", activity)
        self.git("-c", "user.name=Release test", "-c", "user.email=test@example.invalid",
                 "commit", "-qm", "Legacy console fixture")
        revision = self.git("rev-parse", "HEAD").strip()
        legacy_files = (
            "bob-entwickler/app.py", "bob-entwickler/goals.py",
            "bob-entwickler/drafts.py", "bob-entwickler/publish.py",
            "bob-entwickler/README.md",
        )
        output = self.root / "legacy-release"
        # Reproduce the old packager; verification below uses the current code.
        with patch("tools.bob_developer_release.CONSOLE_FILES", legacy_files):
            package(self.repo, output, self.apk, revision)
        (self.repo / activity).write_text("uncommitted local journal implementation")
        verify(self.repo, output, revision)
        with zipfile.ZipFile(output / ASSETS[0], "a") as archive:
            archive.writestr(activity, (self.repo / activity).read_text())
        self.refresh_archive_checksums(output)
        with self.assertRaisesRegex(ValueError, "Unexpected console archive contents"):
            verify(self.repo, output, revision)

    def test_downloaded_wrong_revision_and_duplicate_checksum_entries_fail(self):
        output = self.root / "release"
        package(self.repo, output, self.apk, self.sha)
        manifest = json.loads((output / "BUILD.json").read_text())
        manifest["sourceSha"] = "f" * 40
        (output / "BUILD.json").write_text(json.dumps(manifest))
        with self.assertRaisesRegex(ValueError, "provenance"):
            verify(self.repo, output, self.sha)
        output = self.root / "second-release"
        package(self.repo, output, self.apk, self.sha)
        checksums = output / "SHA256SUMS.txt"
        checksums.write_text(checksums.read_text() * 2)
        with self.assertRaisesRegex(ValueError, "checksum list"):
            verify(self.repo, output, self.sha)

    def test_extra_output_files_cannot_be_accidentally_published(self):
        output = self.root / "release"
        output.mkdir()
        extra = output / "private.sqlite3"
        extra.write_bytes(b"private fixture")
        with self.assertRaisesRegex(ValueError, "new or empty"):
            package(self.repo, output, self.apk, self.sha)
        self.assertEqual(list(output.iterdir()), [extra])
        self.assertEqual(extra.read_bytes(), b"private fixture")

    def test_stable_bundle_uses_verified_identity_and_rechecks_download(self):
        output = self.root / "stable"
        identity = {"applicationId": "ch.bob.entwickler.stable", "versionCode": 20123,
                    "certificateSha256": "ab" * 32, "signatureVerified": True}
        options = {"variant": "stable", "version_code": 20123,
                   "certificate_sha256": "ab" * 32, "apkanalyzer": "analyzer", "apksigner": "signer"}
        with patch("tools.bob_developer_release.verify_apk", return_value=identity) as gate:
            package(self.repo, output, self.apk, self.sha, **options)
            self.assertGreaterEqual(gate.call_count, 2)
            self.assertEqual(gate.call_args.args[0], output / "Bob-Entwickler.apk")
            manifest = json.loads((output / "BUILD.json").read_text())
            self.assertEqual(manifest["kind"], VARIANTS["stable"][1])
            self.assertEqual(manifest["android"], identity)
            self.assertEqual(set(manifest["files"]), set(VARIANTS["stable"][0]))
            self.assertFalse((output / "Bob-Entwickler-debug.apk").exists())
            verify(self.repo, output, self.sha, **options)
        with patch("tools.bob_developer_release.verify_apk", side_effect=ValueError("wrong downloaded signer")):
            with self.assertRaisesRegex(ValueError, "wrong downloaded signer"):
                verify(self.repo, output, self.sha, **options)

    def test_stable_signature_failure_cannot_create_release_output(self):
        output = self.root / "rejected"
        with patch("tools.bob_developer_release.verify_apk", side_effect=ValueError("signature mismatch")):
            with self.assertRaisesRegex(ValueError, "signature mismatch"):
                package(self.repo, output, self.apk, self.sha, variant="stable")
        self.assertFalse(output.exists())

    def test_existing_stable_bundle_uses_its_published_source_after_main_advances(self):
        output = self.root / "stable"
        identity = {"applicationId": "ch.bob.entwickler.stable", "versionCode": 20123,
                    "certificateSha256": "ab" * 32, "signatureVerified": True}
        options = {"variant": "stable", "version_code": 20123,
                   "certificate_sha256": "ab" * 32, "apkanalyzer": "analyzer", "apksigner": "signer"}
        with patch("tools.bob_developer_release.verify_apk", return_value=identity):
            package(self.repo, output, self.apk, self.sha, **options)
            (self.repo / "server.py").write_text("unrelated = True\n")
            self.git("add", ".")
            self.git("-c", "user.name=Release test", "-c", "user.email=test@example.invalid",
                     "commit", "-qm", "Unrelated main change")
            with self.assertRaisesRegex(ValueError, "Checkout"):
                verify(self.repo, output, self.sha, **options)
            source = self.root / "published-source"
            self.git("-c", "core.hooksPath=/dev/null", "worktree", "add", "--detach", "--no-checkout",
                     str(source), self.sha)
            # Run this current verifier; use the older worktree only for Git reads.
            verify(source, output, self.sha, **options)
            (output / "Bob-Entwickler.apk").write_bytes(b"damaged existing download")
            with self.assertRaisesRegex(ValueError, "differs from its manifest"):
                verify(source, output, self.sha, **options)


if __name__ == "__main__":
    unittest.main()
