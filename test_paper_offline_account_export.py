import hashlib
import json
import ctypes
import os
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest.mock import patch

from paper_offline_account_export import export, publish_export
from paper_portfolios import names


class HandoffTest(unittest.TestCase):
    @unittest.skipUnless(hasattr(ctypes.CDLL(None), "renameat2"), "requires renameat2")
    def test_without_hardlinks_publishes_once_and_preserves_existing_files(self):
        with tempfile.TemporaryDirectory() as folder, patch.object(os, "link", None, create=True):
            staged = Path(folder) / "staged.zip"
            destination = Path(folder) / "export.zip"
            staged.write_bytes(b"first")
            staged.chmod(0o600)
            publish_export(staged, destination)
            self.assertFalse(staged.exists())
            self.assertEqual(destination.stat().st_mode & 0o777, 0o600)
            staged.write_bytes(b"second")
            with self.assertRaises(FileExistsError):
                publish_export(staged, destination)
            self.assertEqual(destination.read_bytes(), b"first")
            self.assertEqual(staged.read_bytes(), b"second")

    def test_exact_private_subset_and_no_partial_publish(self):
        with tempfile.TemporaryDirectory() as fd:
            root = Path(fd)
            source = root / "archive.zip"
            dest = root / "paper.zip"
            rows = b"1\t{}\n"
            tables = ["bob_paper_products", "bob_rule_learning", "bob_independent_intraday_paper",
                      "bob_confirmed_scenario_shadow", "bob_model_paper_trial",
                      *names("trend800nov").values(), "unrelated"]
            entries = []
            with zipfile.ZipFile(source, "w") as z:
                for i, table in enumerate(tables):
                    file = f"{i}.copy"
                    z.writestr(file, rows)
                    entries.append(dict(name=table, segment=0, columns=[["id", "integer"], ["payload", "jsonb"]],
                                        file=file, rows=1, bytes=len(rows), sha256=hashlib.sha256(rows).hexdigest()))
                z.writestr("manifest.json", json.dumps(dict(version="bob-evidence-archive-v3",
                           tables=entries, createdAt="2026-12-06T00:26:05Z")))
            with patch("paper_offline_account_export.verified_receipt_digest",
                       return_value=hashlib.sha256(source.read_bytes()).hexdigest()):
                with self.assertRaisesRegex(ValueError, "missing"):
                    export(source, None, ["normal1000nov"], dest)
                self.assertFalse(dest.exists())
                self.assertEqual(export(source, None, ["trend800nov"], dest), len(tables)-1)
                with self.assertRaises(FileExistsError):
                    export(source, None, ["trend800nov"], dest)
            with zipfile.ZipFile(dest) as result:
                self.assertNotIn("8.copy", result.namelist())
                self.assertEqual(result.read("0.copy"), rows)
