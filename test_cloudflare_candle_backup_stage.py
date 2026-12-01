import hashlib
import json
from pathlib import Path
import sqlite3
import tempfile
import unittest
import zipfile

import cloudflare_candle_backup_stage as b
from cloudflare_candle_history_bundle import pack
from cloudflare_candle_snapshot_receipt import verify_snapshot
from test_cloudflare_candle_history_receipt import sample
from test_cloudflare_candle_delta import NOW

def fixture(path, rows, *, bad_checksum=False):
    columns = list(b.COLUMNS.items())
    def field(value):
        return str(value).replace("\\", "\\\\").replace("\t", "\\t").replace("\n", "\\n")
    segments = []
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as z:
        # Reverse segment order by data clock, since the original backup sorts
        # each COPY segment independently, not by the global primary key.
        for i, row in enumerate(reversed(rows)):
            row = dict(row, payload=json.dumps(row["payload"], ensure_ascii=True),
                       recorded_at=row["recorded_at"].replace("T", " ").replace("Z", "+00"))
            raw = ("\t".join(field(row[k]) for k, _ in columns) + "\n").encode()
            name = str(i) + ".copy"
            z.writestr(name, raw)
            segments.append(dict(name=b.TABLE, segment=i, file=name, columns=columns,
                                 bytes=len(raw), rows=1,
                                 sha256="0"*64 if bad_checksum else hashlib.sha256(raw).hexdigest()))
        z.writestr("manifest.json", json.dumps(dict(version="bob-evidence-archive-v3",
                    createdAt="2026-11-29T22:00:00+00:00", tables=segments)))
    return hashlib.sha256(path.read_bytes()).hexdigest()

class BackupStageTests(unittest.TestCase):
    def test_verified_copy_to_archive_roundtrip(self):
        rows = sample()
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp)/"evidence.zip"
            expected = fixture(path, rows)
            db = sqlite3.connect(":memory:")
            self.addCleanup(db.close)
            staged = b.stage(path, expected, db, now=NOW)
            self.assertEqual(staged["rows"], len(rows))
            self.assertEqual(list(b.pages(db)), [rows])
            receipt = b.source_receipt(db, staged, now=NOW)
            self.assertEqual(verify_snapshot(receipt, [pack(rows, now=NOW)], now=NOW), receipt)

    def test_bad_checksum_and_duplicates_leave_no_stage(self):
        rows = sample()
        with tempfile.TemporaryDirectory() as tmp:
            for i, (data, corrupt) in enumerate(((rows, True), ([rows[0], rows[0]], False))):
                path = Path(tmp)/f"bad-{i}.zip"
                expected = fixture(path, data, bad_checksum=corrupt)
                db = sqlite3.connect(":memory:")
                self.addCleanup(db.close)
                with self.assertRaises((ValueError, sqlite3.IntegrityError)):
                    b.stage(path, expected, db, now=NOW)
                self.assertIsNone(db.execute("SELECT name FROM sqlite_master WHERE name='candle_stage'").fetchone())

    def test_independent_archive_hash_required(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp)/"evidence.zip"
            fixture(path, sample())
            db = sqlite3.connect(":memory:")
            self.addCleanup(db.close)
            with self.assertRaises(ValueError):
                b.stage(path, "0"*64, db, now=NOW)
