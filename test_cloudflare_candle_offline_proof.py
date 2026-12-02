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
