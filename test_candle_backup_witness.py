import hashlib
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
import zipfile

import candle_backup_witness as witness
from cloudflare_candle_delta import canonical
from test_cloudflare_candle_backup_stage import fixture
from test_cloudflare_candle_history_receipt import sample


class CandleBackupWitnessTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.path = Path(folder.name) / 'backup.zip'

    def inputs(self, rows, bad_checksum=False):
        sha = fixture(self.path, rows, bad_checksum=bad_checksum)
        with zipfile.ZipFile(self.path) as z:
            export = dict(json.loads(z.read('manifest.json')), sha256=sha, sourceSchema='public')
        receipt = dict(restoreVerified=True, remoteDownloadVerified=True, encryptionVerified=True,
                       archiveSha256=sha, studyArchiveSnapshotAt=export['createdAt'],
                       restoredResearchRows={'bob_candle_evidence': len(rows)})
        return export, receipt

    def test_joined_segments_match_source_and_detect_correction_with_equal_count(self):
        rows = sample()
        export, receipt = self.inputs(rows)
        proof = witness.from_restored_backup(self.path, export, receipt)
        ordered = sorted(rows,key=lambda r:(r['source_key'],str(r['open_time']),r['fingerprint']))
        expected = hashlib.sha256(''.join(canonical(r)+'\n' for r in ordered).encode()).hexdigest()
        self.assertEqual((proof['count'], proof['sha256']), (len(rows), expected))
        changed = [{**r,'recorded_at':'2026-11-28T00:00:00.123456Z'} for r in rows]
        revised = witness.from_restored_backup(self.path, *self.inputs(changed))
        self.assertEqual(revised['count'],proof['count'])
        self.assertNotEqual(revised['sha256'],proof['sha256'])

    def test_rejects_duplicate_damaged_segment_or_unbound_receipt(self):
        r = sample()[0]
        for rows, damaged in (([r,r],False),([r],True)):
            with self.assertRaises(ValueError):
                witness.from_restored_backup(self.path,*self.inputs(rows,damaged))
        export, receipt = self.inputs([r])
        with self.assertRaises(ValueError):
            witness.from_restored_backup(self.path,export,dict(receipt,archiveSha256='0'*64))
        with self.assertRaises(ValueError):
            witness._exact_float('13.30000000000000000000001')

    def test_normal_encrypted_backup_persists_only_verified_or_explicitly_unavailable(self):
        import drive_evidence_archive as runner
        from test_drive_evidence_archive import FakeDrive
        rows=sample()
        for corrupt in (False, True):
            export, restored = self.inputs(rows,bad_checksum=corrupt)
            def export_fixture(dsn, dest, **kwargs):
                dest.write_bytes(self.path.read_bytes())
                return {**export,'databaseBytes':100}
            drive=FakeDrive()
            with tempfile.TemporaryDirectory() as work, \
                    patch.dict(os.environ,{'BOB_ARCHIVE_ENCRYPT_BEFORE_UPLOAD':'1',
                               'PUSH_SERVICE_TOKEN':'fixture-only-'+'v'*48}), \
                    patch.object(runner,'verify_restore_isolation',return_value='separate-database-instance'), \
                    patch.object(runner.archive,'export',side_effect=export_fixture), \
                    patch.object(runner.archive,'restore_check',return_value=restored.copy()):
                runner.run('source','restore',work,drive)
            proof=json.loads(drive.files['1'])['candleOriginals']
            self.assertEqual(proof['status'],'unavailable' if corrupt else 'verified')
            if corrupt:
                self.assertNotIn('sha256',proof)
