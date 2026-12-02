import hashlib
import json
from datetime import datetime, timezone
from pathlib import Path
import sqlite3
import tempfile
import unittest
import zipfile

import cloudflare_candle_backup_stage as b
from cloudflare_candle_history_receipt import receipt
from cloudflare_candle_history_bundle import pack
from cloudflare_candle_snapshot_receipt import verify_snapshot
from test_cloudflare_candle_history_receipt import sample
from test_cloudflare_candle_delta import candles, NOW

def fixture(path, rows, *, bad_checksum=False, created_at="2026-11-29T22:00:00+00:00"):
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
                    createdAt=created_at, tables=segments)))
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

    def test_hour_coverage_uses_exact_copy_fingerprint_and_backup_cutoff(self):
        hour = 3600000
        cutoff = (NOW // 3600 - 1) * hour
        stamp = datetime.fromtimestamp(cutoff / 1000, timezone.utc)
        key = "biquote/1h"

        def original(clock, *, scale=False, wrong=False, after=False):
            payload = dict(candles(1)[0], openTime=clock)
            if scale:
                payload["low"] = float(payload["low"])
            digest = hashlib.sha256(json.dumps(payload, ensure_ascii=True).encode()).hexdigest()
            observed = datetime.fromtimestamp((cutoff + (1000 if after else -1000)) / 1000,
                                              timezone.utc)
            return dict(source_key=key, open_time=clock, fingerprint="a" * 64 if wrong else digest,
                        payload=payload, recorded_at=observed.strftime("%Y-%m-%dT%H:%M:%S.%fZ"))

        unique, ambiguous, invalid, empty = [cutoff - i * hour for i in (4, 3, 2, 1)]
        real = original(unique, scale=True)
        rows = [real, original(unique, after=True), original(ambiguous),
                original(ambiguous, scale=True), original(invalid, wrong=True)]
        with tempfile.TemporaryDirectory() as tmp, sqlite3.connect(":memory:") as db:
            path = Path(tmp) / "original.zip"
            digest = fixture(path, rows, created_at=stamp.isoformat())
            result = b.stage(path, digest, db, now=NOW)
            verified = b.source_receipt(db, result, now=NOW)
            options = dict(source_key=key, clocks=[empty, invalid, ambiguous, unique],
                           manifest="b" * 64, now=NOW)
            proof = b.original_hour_coverage(db, result, verified, **options)
            self.assertEqual(proof["asOfMs"], cutoff)
            self.assertEqual(proof["sourceReceiptSha256"], verified["sha256"])
            per_clock = proof["clocks"]
            self.assertEqual(per_clock[str(unique)], dict(count=1,
                sha256=receipt([real], now=stamp.timestamp())["sha256"], fingerprintValid=True))
            self.assertEqual(per_clock[str(ambiguous)]["count"], 2)
            self.assertNotIn("fingerprintValid", per_clock[str(ambiguous)])
            self.assertFalse(per_clock[str(invalid)]["fingerprintValid"])
            self.assertEqual(per_clock[str(empty)]["count"], 0)
            self.assertNotIn("legacyWriterDrainVerified", proof)
            with self.assertRaises(ValueError):
                b.original_hour_coverage(db, result, verified, **dict(options, clocks=[cutoff]))
            with self.assertRaises(ValueError):
                b.original_hour_coverage(db, result, dict(verified, count=0), **options)
