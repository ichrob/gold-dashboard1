import json
from datetime import datetime
from pathlib import Path
import os
import tempfile
import unittest
from unittest.mock import patch

import drive_archive_encryption as encryption
import cloudflare_candle_offline_proof as p
from test_cloudflare_candle_backup_stage import fixture
from test_cloudflare_candle_history_receipt import sample
from test_cloudflare_candle_delta import NOW

class OfflineCandleProofTests(unittest.TestCase):
    def test_verified_encrypted_backup_and_count_gate(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            scratch = root/"private"
            scratch.mkdir(mode=0o700)
            source = root/"fixture.zip"
            encrypted = root/"fixture.zip.aesgcm"
            receipt = root/"verified.json"
            rows = sample()
            digest = fixture(source, rows)
            data = dict(version="bob-evidence-archive-v3",
                        scope="reviewed-evidence-tables-not-full-database-backup",
                        encryptionVerified=True,
                        encryptionVersion="aes-256-gcm-stream-v1",
                        remoteDownloadVerified=True, restoreVerified=True,
                        restoreIsolation="separate-database-instance",
                        deletionPermitted=False, evidenceDeleted=False,
                        recoveryKeyVerified=True, archiveSha256=digest,
                        restoredResearchRows={"bob_candle_evidence":len(rows)})
            receipt.write_text(json.dumps(data))
            with patch.dict(os.environ, {"PUSH_SERVICE_TOKEN":"synthetic-fixture-root-1234567890",
                    "BOB_ARCHIVE_RECOVERY_ROOT_TOKEN":"synthetic-fixture-root-1234567890"}):
                encryption.seal(source, encrypted, digest)
                with patch.object(p.shutil,"disk_usage",
                        return_value=type("Usage",(),{"free":4*1024**3})()):
                    clock = int(datetime.fromisoformat("2026-11-29T21:00:00+00:00").timestamp() * 1000)
                    result = p.proof(encrypted, receipt, scratch, now=NOW,
                                     hour_request={"source_key":"biquote/1h", "clocks":[clock],
                                                   "manifest":"b" * 64})
                    self.assertEqual(result["originalHourCoverage"]["clocks"][str(clock)]["count"], 0)
                    self.assertNotIn("legacyWriterDrainVerified", result["originalHourCoverage"])
                    self.assertEqual(result["verifiedRows"],len(rows))
                    self.assertFalse(result["remoteUpload"])
                    self.assertFalse(result["productionDataChanged"])
                    self.assertEqual(list(scratch.iterdir()),[])
                    data["restoredResearchRows"]["bob_candle_evidence"] += 1
                    receipt.write_text(json.dumps(data))
                    with self.assertRaises(ValueError):
                        p.proof(encrypted, receipt, scratch, now=NOW)
                    self.assertEqual(list(scratch.iterdir()),[])
                    data["restoredResearchRows"]["bob_candle_evidence"] = len(rows)
                    receipt.write_text(json.dumps(data))
                    raw = encrypted.read_bytes()
                    encrypted.write_bytes(raw[:-1]+bytes([raw[-1]^1]))
                    with self.assertRaises(ValueError):
                        p.proof(encrypted, receipt, scratch, now=NOW)
                    self.assertEqual(list(scratch.iterdir()),[])
            self.assertTrue(source.exists())
            self.assertTrue(encrypted.exists())

    def test_prepare_hour_tails_from_verified_backup_without_network(self):
        import hashlib
        from datetime import timezone
        from cloudflare_candle_delta import canonical
        from cloudflare_candle_history_bundle import pack, restore
        from cloudflare_candle_snapshot_receipt import SnapshotReceipt
        from test_cloudflare_candle_delta import candles
        step=3600000
        cutoff=(NOW//3600-1)*step
        key="biquote/1h"
        def original(clock, finger):
            return dict(source_key=key,open_time=clock,fingerprint=finger*64,
                        payload=dict(candles(1)[0],openTime=clock),
                        recorded_at=datetime.fromtimestamp((cutoff-1000)/1000,timezone.utc)
                        .strftime("%Y-%m-%dT%H:%M:%S.%fZ"))
        base_row=original(cutoff-3*step,"a")
        newer=[original(cutoff-2*step,"b"),original(cutoff-step,"c")]
        page,_=pack([base_row],now=NOW)
        sr=SnapshotReceipt("fixture-base",now=NOW);sr.add([base_row])
        base=dict(version=1,key=key,source=sr.result(),pages=[page])
        # Round-trip the manifest just as it is received from R2.
        base=json.loads(canonical(base))
        pin=hashlib.sha256(canonical(base).encode("ascii")).hexdigest()
        request=[dict(baseManifest=base,baseSha256=pin)]
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);scratch=root/"private";scratch.mkdir(mode=0o700)
            source=root/"fixture.zip";encrypted=root/"fixture.aesgcm";receipt=root/"verified.json"
            digest=fixture(source,[base_row]+newer,created_at=datetime.fromtimestamp(cutoff/1000,timezone.utc).isoformat())
            receipt.write_text(json.dumps(dict(version="bob-evidence-archive-v3",
                scope="reviewed-evidence-tables-not-full-database-backup",encryptionVerified=True,
                encryptionVersion="aes-256-gcm-stream-v1",remoteDownloadVerified=True,
                restoreVerified=True,restoreIsolation="separate-database-instance",
                deletionPermitted=False,evidenceDeleted=False,recoveryKeyVerified=True,
                archiveSha256=digest,restoredResearchRows={"bob_candle_evidence":3})))
            with patch.dict(os.environ,{"PUSH_SERVICE_TOKEN":"synthetic-fixture-root-1234567890",
                    "BOB_ARCHIVE_RECOVERY_ROOT_TOKEN":"synthetic-fixture-root-1234567890"}):
                encryption.seal(source,encrypted,digest)
                with patch.object(p.shutil,"disk_usage",return_value=type("Usage",(),{"free":4*1024**3})()):
                    result=p.proof(encrypted,receipt,scratch,now=NOW,hour_tail_request=request)
                    proof=result["hourTailPreparation"]
                    self.assertFalse(proof["remoteUpload"])
                    self.assertFalse(proof["writerDrainVerified"])
                    self.assertTrue(proof["earlierClockCorrectionsVerified"])
                    self.assertEqual(proof["tails"][0]["baseComparison"]["rows"], 1)
                    self.assertFalse(proof["postBackupCoverageVerified"])
                    info=proof["tails"][0];self.assertEqual(info["rows"],2)
                    output=Path(proof["outputDirectory"])
                    manifest=json.loads((output/info["manifest"]/"manifest.json").read_text())
                    self.assertEqual(hashlib.sha256(canonical(manifest).encode("ascii")).hexdigest(),info["manifest"])
                    pg=manifest["pages"][0]
                    self.assertEqual(restore(pg,(output/info["manifest"]/pg["compressedSha256"]).read_bytes(),now=NOW),newer)
                    self.assertEqual(len(list(scratch.iterdir())),1)
                    with self.assertRaisesRegex(ValueError,"pinned H1 base mismatch"):
                        p.proof(encrypted,receipt,scratch,now=NOW,hour_tail_request=[dict(request[0],baseSha256="0"*64)])
                    self.assertEqual(len(list(scratch.iterdir())),1)
            self.assertTrue(encrypted.exists())

    def test_base_comparison_detects_older_clock_revision(self):
        import sqlite3
        from cloudflare_candle_snapshot_receipt import SnapshotReceipt
        rows = sample()
        key = rows[0]["source_key"]
        row = rows[0]
        expected = SnapshotReceipt("pinned-base", now=NOW)
        expected.add([row])
        base = {"key": key, "source": expected.result()}
        with sqlite3.connect(":memory:") as db:
            db.execute("CREATE TABLE candle_stage(source_key, open_time, fingerprint, row_json)")
            def insert(record):
                db.execute("INSERT INTO candle_stage VALUES(?,?,?,?)",
                           (key, record["open_time"], record["fingerprint"], json.dumps(record)))
            self.assertFalse(p.compare_base_history(db, base, now=NOW)["matches"])
            insert(row)
            self.assertTrue(p.compare_base_history(db, base, now=NOW)["matches"])
            changed = dict(row, fingerprint="e"*64)
            self.assertNotEqual(row["fingerprint"], changed["fingerprint"])
            insert(changed)
            check = p.compare_base_history(db, base, now=NOW)
            self.assertFalse(check["matches"])
            self.assertEqual(check["rows"], 2)
            from cloudflare_candle_history_bundle import restore
            with tempfile.TemporaryDirectory() as tmp:
                folder = Path(tmp)
                # Later observation of the extra revision can be isolated exactly.
                later = dict(changed, recorded_at="2026-11-30T00:00:00.000000Z")
                db.execute("UPDATE candle_stage SET row_json=? WHERE fingerprint=?",
                           (json.dumps(later), later["fingerprint"]))
                result = p.stage_base_difference(db, base, check, folder, now=NOW)
                self.assertEqual(result["kind"], "verified-additions")
                def unpack(result):
                    return [r for page in result["pages"] for r in restore(
                        page, (folder/page["compressedSha256"]).read_bytes(), now=NOW)]
                self.assertEqual(unpack(result), [later])
                # A changed original with the same identity cannot pass the full digest.
                altered = dict(row, recorded_at="2026-11-29T00:00:00.000000Z")
                db.execute("UPDATE candle_stage SET row_json=? WHERE fingerprint=?",
                           (json.dumps(altered), row["fingerprint"]))
                result = p.stage_base_difference(db, base, check, folder, now=NOW)
                self.assertEqual(result["kind"], "source-prefix-for-comparison")
                self.assertCountEqual([r["recorded_at"] for r in unpack(result)],
                                      [later["recorded_at"], altered["recorded_at"]])
