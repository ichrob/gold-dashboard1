"""Existing uploads may be verified, never exported again or duplicated at retry."""
import hashlib
import json
import os
import tempfile
import unittest
import zipfile
from datetime import datetime, timezone
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

import archive_upload_recovery as recovery
import drive_archive_encryption as sealing

STAMP = '20261125T003911Z'
FILE = 'fixture-archive-id'
RESERVED = 'fixture-receipt-id'
START = datetime(2026, 11, 25, 0, 39, 11, tzinfo=timezone.utc)
DAY = START.date()
SOURCE = 'postgresql://localhost/source'
TARGET = 'postgresql://separate/target'
ROOT = 'unit-fixture-' * 5


class Missing(Exception):
    resp = SimpleNamespace(status=404)


class Records:
    def __init__(self):
        self.original = ('running', START)
        self.recovery = ('running', {})
        self.writes = []

    def __call__(self): return self
    def __enter__(self): return self
    def __exit__(self, *args): pass

    def execute(self, sql, args):
        if sql.startswith('SELECT status,updated_at'):
            return Mock(fetchone=Mock(return_value=self.original))
        if sql.startswith('SELECT status,receipt'):
            return Mock(fetchone=Mock(return_value=self.recovery))
        if sql.startswith('UPDATE '):
            status, data, day, key, expected_count = args
            if self.recovery[0] not in ("failed","running") or self.recovery[1].get("recoveryAttempts",0) != expected_count:
                return Mock(rowcount=0)
            assert key.startswith('verify-upload-')
            self.writes.append((status, json.loads(data)))
            self.recovery = self.writes[-1]
        return Mock(rowcount=1)


class ExistingRecoveryTests(unittest.TestCase):
    def test_target_requires_explicit_day_and_size_bounds(self):
        requested = f'{STAMP}/{FILE}/100'
        self.assertEqual(recovery.requested(requested, DAY), (STAMP, FILE, 100, START))
        self.assertIsNone(recovery.requested(requested, DAY.replace(day=26)))
        self.assertIsNone(recovery.requested('', DAY))
        for invalid in [f'{STAMP}/bad/100', f'{STAMP}/{FILE}/1', f'{STAMP}/{FILE}/-1']:
            with self.subTest(invalid=invalid), self.assertRaises(ValueError):
                recovery.requested(invalid, DAY)

    def test_existing_remote_object_is_authenticated_with_both_keys_and_restore_checked(self):
        manifest = dict(version='bob-evidence-archive-v3', createdAt=START.isoformat(),
                        sourceSchema='public', sourceDatabase='source', databaseBytes=100,
                        scope='reviewed-evidence-tables-not-full-database-backup')
        env = dict(PUSH_SERVICE_TOKEN=ROOT, BOB_ARCHIVE_RECOVERY_ROOT_TOKEN=ROOT,
                   DATABASE_URL=SOURCE, BOB_ARCHIVE_RESTORE_DATABASE_URL=TARGET)
        with tempfile.TemporaryDirectory() as directory, patch.dict(os.environ, env):
            root = Path(directory)
            path = root/'original.zip'
            encrypted = root/'original.aesgcm'
            with zipfile.ZipFile(path, 'w') as archive:
                archive.writestr('manifest.json', json.dumps(manifest))
            plain_digest = recovery.archive.digest(path)
            proof = sealing.seal(path, encrypted, plain_digest)
            data = encrypted.read_bytes()
            size = len(data)
            digest = proof['ciphertextSha256']
            drive = Mock(folder_id='folder')
            metadata = dict(id=FILE,name=f'bob-evidence-{STAMP}.zip.aesgcm',
                            parents=['folder'],size=str(size),shared=False,trashed=False,
                            sha256Checksum=digest, appProperties={'bobArchiveSha256':digest})
            def download(file_id, dest, *, max_bytes):
                self.assertEqual((file_id,max_bytes),(FILE,size))
                dest.write_bytes(data)
            drive.download.side_effect=download
            req=(STAMP,FILE,size,START)
            with patch('aiven_health.configured', return_value=True), \
                 patch('drive_evidence_archive.verify_restore_isolation',
                       return_value='separate-database-instance'), \
                 patch.object(recovery, '_metadata', return_value=metadata), \
                 patch.object(recovery.archive, 'restore_check', return_value={
                     'restoreVerified':True,'deletionPermitted':False}) as restored:
                receipt = recovery._restore(drive,req,root,Mock())
                restored.assert_called_once_with(root/'verified.zip',plain_digest,TARGET)
                self.assertTrue(receipt['recoveryKeyVerified'])
                self.assertTrue(receipt['verifiedExistingUpload'])
                self.assertEqual(receipt['originalSnapshotAt'],START.isoformat())
                self.assertFalse(receipt['deletionPermitted'])
                with patch.dict(metadata, shared=True), self.assertRaises(ValueError):
                    recovery._restore(drive,req,root,Mock())
            drive.upload.assert_not_called()

    def test_reserved_receipt_publication_reuses_uploaded_file_and_validates_readback(self):
        req=(STAMP,FILE,200,START)
        drive=Mock(folder_id='folder')
        files={}
        def upload(path, sha, *, reserved_id):
            files[reserved_id]=(path.name,path.read_bytes(),sha)
        def metadata(_, file_id):
            if file_id not in files: raise Missing()
            name,data,digest=files[file_id]
            return dict(id=file_id,name=name,size=str(len(data)),parents=['folder'],
                        shared=False,trashed=False,sha256Checksum=digest,
                        appProperties={'bobArchiveSha256':digest})
        drive.upload.side_effect=upload
        drive.download.side_effect=lambda key,path,max_bytes: path.write_bytes(files[key][1])
        with patch.object(recovery,'_metadata', side_effect=metadata):
            for _ in range(2):
                with tempfile.TemporaryDirectory() as tmp:
                    recovery._publish(drive,req,RESERVED,dict(proof='fixture'),Path(tmp))
            drive.upload.assert_called_once()
            with tempfile.TemporaryDirectory() as tmp, self.assertRaises(ValueError):
                recovery._publish(drive,req,RESERVED,dict(proof='different'),Path(tmp))
            self.assertEqual(drive.upload.call_count,1)

    def test_resumes_same_receipt_after_publication_error_without_repeating_restore(self):
        db=Records()
        drive=Mock()
        drive.api.files.return_value.generateIds.return_value.execute.return_value={'ids':[RESERVED]}
        req=(STAMP,FILE,200,START)
        result=dict(restoreVerified=True,remoteDownloadVerified=True,deletionPermitted=False)
        with tempfile.TemporaryDirectory() as tmp, patch.dict(os.environ,{
                'BOB_ARCHIVE_WORK_DIRECTORY':tmp,'BOB_ARCHIVE_CREDENTIAL_SOURCE':'encrypted-store'}), \
             patch('archive_runtime.drive_client',return_value=drive), \
             patch.object(recovery,'_restore',return_value=result) as restored, \
             patch.object(recovery,'_publish',side_effect=[TimeoutError('private'),None]) as publish:
            self.assertEqual(recovery.verify_claim(db,DAY,'scheduled',req,progress=Mock())['status'],'failed')
            final=recovery.verify_claim(db,DAY,'scheduled',req,progress=Mock())
            self.assertEqual(final['status'],'verified-existing-upload')
            self.assertEqual(db.recovery[0], 'verified-existing-upload')
            self.assertEqual(final['receipt']['receiptFileId'],RESERVED)
            self.assertEqual(recovery.verify_claim(db,DAY,'scheduled',req,progress=Mock())['status'],
                             'already-attempted-today')
            restored.assert_called_once()
            self.assertEqual(publish.call_count,2)
            self.assertEqual(publish.call_args_list[0].args[2:4],publish.call_args_list[1].args[2:4])
            self.assertEqual(db.original,('running',START))
            self.assertNotIn('private',str(db.writes))

    def test_recovered_upload_is_private_evidence_but_never_a_writer_receipt(self):
        import cold_decision_product_writer
        import storage_brief
        import storage_budget
        receipt = dict(restoreVerified=True, remoteDownloadVerified=True, recoveryKeyVerified=True,
                       restoreTargetPolicy='aiven-uri-validated', originalSnapshotAt=START.isoformat(),
                       scope='reviewed-evidence-tables-not-full-database-backup', driveFileId='private-file')
        entry=storage_budget._sanitized_archive_attempt(('verified-existing-upload', START, {'receipt':receipt}))
        worker={'latestPersistedAttempt': entry}
        self.assertNotEqual(cold_decision_product_writer._proof_state(worker, START.timestamp()),
                            'verified-fresh')
        view = storage_brief.project({'status':'observed','archiveWorker':worker})['archive']['existingUploadRecovery']
        self.assertEqual(view['originalSnapshotAt'], START.isoformat())
        self.assertTrue(view['restoreVerified'])
        self.assertFalse(view['deletionPermitted'])
        self.assertNotIn('private-file', json.dumps(view))

    def test_previous_worker_cannot_overwrite_a_newer_attempt_or_final_result(self):
        db = Records()
        db.recovery = ('running', {'recoveryAttempts': 2})
        with self.assertRaises(RuntimeError):
            recovery._save(db, DAY, 'verify-upload-fixture', 'failed', {}, 1)
        self.assertEqual(db.recovery, ('running', {'recoveryAttempts': 2}))
        db.recovery = ('verified', {'receipt': {'restoreVerified': True}})
        with self.assertRaises(RuntimeError):
            recovery._save(db, DAY, 'verify-upload-fixture', 'failed', {}, 0)
        self.assertEqual(db.recovery[0], 'verified')

    def test_refuses_wrong_claim_and_exhausted_attempts_before_drive(self):
        db=Records()
        req=(STAMP,FILE,200,START)
        with patch('archive_runtime.drive_client') as drive:
            db.original=('verified',START)
            self.assertEqual(recovery.verify_claim(db,DAY,'scheduled',req,progress=Mock())['status'],'blocked')
            db.original=('running',START)
            db.recovery=('running',{'recoveryAttempts':3})
            self.assertEqual(recovery.verify_claim(db,DAY,'scheduled',req,progress=Mock())['status'],'blocked')
            drive.assert_not_called()
