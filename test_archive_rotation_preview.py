import hashlib
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
import zipfile

import archive_rotation_preview as preview
import evidence_archive as archive
from archive_rotation import SCOPE


class OfflineRotationPreviewTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)

    def snapshot(self, day, count):
        path = self.root / f"{day}.zip"
        rows = sorted(hashlib.sha256(str(i).encode()).hexdigest() for i in range(count))
        payload = "".join(row + "\n" for row in rows).encode()
        part = dict(file="0.copy", name="evidence", columns=[["data", "text"]],
                    segment=0, rows=count, bytes=len(payload),
                    sha256=hashlib.sha256(payload).hexdigest())
        manifest = dict(version=archive.VERSION, scope=SCOPE, tables=[part],
                        createdAt=f"2026-11-{day}T01:00:00+00:00",
                        sourceSchema="public", sourceDatabase="fixture", postgresVersion=160002)
        with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as z:
            z.writestr("0.copy", payload)
            z.writestr("manifest.json", json.dumps(manifest))
        return path

    def run_preview(self, old, new, **kwargs):
        return preview.preview(old, new, kwargs.get("old_sha", archive.digest(old)),
                               archive.digest(new), "fixture-old-id", "fixture-new-id", self.root)

    def test_real_reconstruction_and_no_mutation(self):
        old, new = self.snapshot(20, 1000), self.snapshot(21, 1002)
        before = [p.read_bytes() for p in (old, new)]
        result = self.run_preview(old, new)
        self.assertEqual(result["status"], "candidate")
        self.assertTrue(result["localReconstructionVerified"])
        self.assertGreater(result["estimatedNetBytes"], 0)
        self.assertEqual(result["physicalBytesFreed"], 0)
        self.assertFalse(result["deletionPermitted"])
        self.assertFalse(result["remoteRestoreVerified"])
        self.assertEqual(before, [p.read_bytes() for p in (old, new)])
        self.assertEqual(set(self.root.iterdir()), {old, new})

    def test_wrong_hash_rejected(self):
        old, new = self.snapshot(20, 100), self.snapshot(21, 102)
        with self.assertRaisesRegex(ValueError, "hash mismatch"):
            self.run_preview(old, new, old_sha="0" * 64)

    def test_insufficient_scratch_does_not_build(self):
        old, new = self.snapshot(20, 100), self.snapshot(21, 102)
        with patch.object(preview.shutil, "disk_usage", return_value=type("Usage", (), {"free": 0})()), \
                patch.object(preview.recipes, "verified_recipe") as build:
            result = self.run_preview(old, new)
        build.assert_not_called()
        self.assertEqual(result["status"], "scratch-insufficient")
        self.assertFalse(result["deletionPermitted"])


if __name__ == "__main__":
    unittest.main()
