import hashlib
import json
from pathlib import Path
import tempfile
import unittest
import zipfile

import report_archive_content_preview as pilot


class ArchiveContentPilotTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)

    def original(self, name, raw, expected=None):
        archive, receipt = self.root/(name+".zip"), self.root/(name+".json")
        manifest = {"version":"bob-evidence-archive-v3", "scope":pilot.SCOPE,
                    "tables":[{"name":"bob_strategy_lab_daily", "file":"0.copy",
                               "columns":[["day","date"],["version","text"],["report","jsonb"]],
                               "bytes":len(raw), "rows":raw.count(b"\n"),
                               "sha256":expected or pilot.sha(raw)}]}
        with zipfile.ZipFile(archive, "w", zipfile.ZIP_DEFLATED) as z:
            z.writestr("manifest.json", json.dumps(manifest))
            z.writestr("0.copy", raw)
        receipt.write_text(json.dumps({"archiveSha256":hashlib.sha256(archive.read_bytes()).hexdigest(),
                                       "scope":pilot.SCOPE, "restoreVerified":True,
                                       "remoteDownloadVerified":True}))
        return archive, receipt

    def test_exact_copy_with_versions_and_escaped_values(self):
        a = self.original("a", b'2026-10-31\tv1\t{"n":1.00000000000000000001,"text":"a\\\\tb"}\n')
        b = self.original("b", b'2026-11-01\tv1\t{"n":1.00000000000000000001,"text":"a\\\\tb"}\n'
                               b'2026-11-02\tv2\t{"n":1.00000000000000000001,"text":"a\\\\tb"}\n')
        r = pilot.preview([a,b])
        self.assertEqual(r["records"],3)
        self.assertEqual(r["uniqueContents"],2)
        self.assertTrue(r["originalCopyBytesVerified"])
        self.assertFalse(r["deletionPermitted"])

    def test_receipt_mismatch_and_duplicate_archive(self):
        a = self.original("a", b'2026-10-31\tv1\t{}\n')
        with self.assertRaisesRegex(ValueError,"receipt mismatch"):
            pilot.preview([a,a])
        a[1].write_text("{}")
        with self.assertRaisesRegex(ValueError,"receipt mismatch"):
            pilot.preview([a])

    def test_manifest_hash_mismatch(self):
        a = self.original("a", b'2026-10-31\tv1\t{}\n', expected="0"*64)
        with self.assertRaisesRegex(ValueError,"segment digest mismatch"):
            pilot.preview([a])

    def test_empty_report_segment(self):
        a = self.original("a", b"")
        r = pilot.preview([a])
        self.assertEqual(r["records"],0)
        self.assertEqual(r["reportSegments"],1)
        self.assertTrue(r["originalCopyBytesVerified"])


if __name__ == "__main__":
    unittest.main()
