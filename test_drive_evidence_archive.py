import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch, MagicMock
import drive_evidence_archive as runner
from test_aiven_readonly_probe import URI as AIVEN_TEST_URI


class FakeDrive:
    def __init__(self, corrupt=False): self.files={}; self.corrupt=corrupt
    def preflight(self, size): return {'availableBytes':10**10}
    def upload(self, path, checksum):
        key=str(len(self.files)); self.files[key]=Path(path).read_bytes(); return key
    def download(self, key, path): Path(path).write_bytes(b'corrupt' if self.corrupt else self.files[key])


class DriveSafety(unittest.TestCase):
    def test_only_configured_archive_preflight_contributes_its_account_quota(self):
        drive = object.__new__(runner.GoogleDrive)
        drive.api = MagicMock()
        drive.parent_id = None
        drive.folder_id = 'fixture'
        drive.api.files().get().execute.return_value = dict(
            shared=False, mimeType='application/vnd.google-apps.folder',
            capabilities={'canAddChildren': True})
        drive.api.about().get().execute.return_value = {
            'storageQuota': {'usage': '600', 'limit': '1000'}}
        with patch.object(runner, '_last_archive_quota', {}), patch.object(runner.time, 'time', return_value=120):
            for configured in (False, True):
                drive._observe_quota = configured
                with self.assertRaisesRegex(ValueError, 'reserve reached'):
                    drive.preflight(0)
                sample = runner.cached_archive_quota()
                if configured:
                    self.assertEqual(sample, dict(used=600, limit=1000, observedAt=120,
                                                  verified=True, unit='bytes'))
                else:
                    self.assertEqual(sample, {})

    def test_traffic_phase_only_logs_completed_file_bytes_without_identity(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'private-name.zip'
            path.write_bytes(b'1234567')
            with patch('builtins.print') as log:
                with runner._traffic_phase('drive-encrypted-upload', path):
                    pass
                with self.assertRaisesRegex(ValueError, 'private error'):
                    with runner._traffic_phase('drive-encrypted-download', path):
                        raise ValueError('private error')
                with runner._traffic_phase('remote-restore'):
                    pass
            records = [json.loads(call.args[0].split(' ', 1)[1]) for call in log.call_args_list]
            self.assertEqual([(r['phase'], r['completed'], r['fileBytes']) for r in records], [
                ('drive-encrypted-upload', True, 7),
                ('drive-encrypted-download', False, None),
                ('remote-restore', True, None)])
            for call in log.call_args_list:
                self.assertTrue(call.args[0].startswith('BOB_ARCHIVE_TRANSFER '))
                self.assertNotIn('private', call.args[0])
            with patch('builtins.print', side_effect=OSError('logging unavailable')):
                with runner._traffic_phase('drive-upload', path):
                    pass
                with self.assertRaisesRegex(ValueError, 'original'):
                    with runner._traffic_phase('drive-upload', path):
                        raise ValueError('original')

    def test_restore_copy_bytes_use_only_successful_complete_segment_lengths(self):
        segments = [{'bytes': 17}, {'bytes': 0}, {'bytes': 23}]
        with patch('builtins.print') as log:
            for phase in ('local-restore', 'remote-restore'):
                with runner._traffic_phase(phase, segments=segments):
                    pass
            for invalid in (None, [], [{'bytes': True}], [{'bytes': 17}, {}]):
                with runner._traffic_phase('local-restore', segments=invalid):
                    pass
            with self.assertRaises(ValueError):
                with runner._traffic_phase('remote-restore', segments=segments):
                    raise ValueError('incomplete restore')
            with runner._traffic_phase('drive-upload'):
                pass
        records = [json.loads(call.args[0].split(' ', 1)[1]) for call in log.call_args_list]
        self.assertEqual([row['logicalCopyBytesSent'] for row in records[:-1]],
                         [40, 40, None, None, None, None, None])
        self.assertNotIn('logicalCopyBytesSent', records[-1])
        self.assertTrue(all(row['fileBytes'] is None for row in records))

    def test_transport_leaves_308_for_resumable_upload_handler(self):
        with patch('google.oauth2.credentials.Credentials.from_authorized_user_info'), patch('googleapiclient.discovery.build') as build:
            runner.GoogleDrive(info={}, folder_id='fixture')
            transport = build.call_args.kwargs['http'].http
            self.assertNotIn(308, transport.redirect_codes)
            self.assertIn(301, transport.redirect_codes)
            self.assertEqual(transport.timeout, 30)

    def test_restore_download_is_mandatory_for_receipt(self):
        for corrupt in (False, True):
            drive=FakeDrive(corrupt)
            def export(dsn,path, **kwargs):
                Path(path).write_bytes(b'original')
                return {'sha256':runner.archive.digest(path),'databaseBytes':600_000_000}
            def verify(path,checksum,dsn, **kwargs):
                if runner.archive.digest(path)!=checksum: raise ValueError('corruption')
                return {'restoreVerified':True,'deletionPermitted':False}
            with tempfile.TemporaryDirectory() as d, patch.object(runner,'verify_restore_isolation',return_value='separate-database-instance'), patch.object(runner.archive,'export',side_effect=export), patch.object(runner.archive,'restore_check',side_effect=verify) as check:
                if corrupt:
                    with self.assertRaisesRegex(ValueError,'corruption'): runner.run('source','restore',d,drive)
                    self.assertEqual(len(drive.files),1)
                else:
                    receipt=runner.run('source','restore',d,drive)
                    self.assertTrue(receipt['remoteDownloadVerified'])
                    self.assertEqual(receipt['storageState'],'below-budget-threshold')
                    self.assertEqual(len(drive.files),2)
                    self.assertFalse(json.loads(drive.files['1'])['deletionPermitted'])
                self.assertEqual(check.call_count,2)

    def test_receipt_binds_restore_provider_policy_without_endpoint(self):
        drive = FakeDrive()
        def export(dsn, path, **kwargs):
            Path(path).write_bytes(b'test-archive')
            return {'sha256': runner.archive.digest(path), 'databaseBytes': 10, 'tables': [{'bytes': 41}]}
        def verify(path, checksum, dsn, **kwargs):
            return {'restoreVerified': True, 'deletionPermitted': False}
        with tempfile.TemporaryDirectory() as directory, \
             patch.object(runner, 'verify_restore_isolation', return_value='separate-database-instance'), \
             patch.object(runner.archive, 'export', side_effect=export), \
             patch.object(runner.archive, 'restore_check', side_effect=verify), patch('builtins.print') as log:
            receipt = runner.run('source', AIVEN_TEST_URI, directory, drive)
        phases = [json.loads(call.args[0].split(' ', 1)[1]) for call in log.call_args_list]
        self.assertEqual([(row['phase'], row['logicalCopyBytesSent']) for row in phases
                          if 'logicalCopyBytesSent' in row], [('local-restore', 41), ('remote-restore', 41)])
        self.assertEqual(receipt['restoreTargetPolicy'], 'aiven-uri-validated')
        self.assertEqual(json.loads(drive.files['1'])['restoreTargetPolicy'], 'aiven-uri-validated')
        self.assertNotIn('aivencloud.com', str(receipt))
        self.assertNotIn('SECRET', str(receipt))

    def test_encrypted_remote_upload_is_ciphertext_and_replays_after_decrypt(self):
        drive=FakeDrive()
        original=b"PRIVATE-DIAGNOSIS-RECORD-DO-NOT-UPLOAD"
        def export(dsn,path,**kwargs):
            Path(path).write_bytes(original)
            return {'sha256':runner.archive.digest(path),'databaseBytes':600_000_000}
        def verify(path,checksum,dsn,**kwargs):
            self.assertEqual(Path(path).read_bytes(),original)
            self.assertEqual(runner.archive.digest(path),checksum)
            return {'restoreVerified':True,'deletionPermitted':False,
                    'archiveSha256':checksum,'version':'bob-evidence-archive-v3',
                    'scope':'reviewed-evidence-tables-not-full-database-backup'}
        with tempfile.TemporaryDirectory() as d, \
             patch.dict('os.environ',{'BOB_ARCHIVE_ENCRYPT_BEFORE_UPLOAD':'1',
                       'PUSH_SERVICE_TOKEN':'secure-test-only-'+'v'*48,
                       'BOB_ARCHIVE_RECOVERY_ROOT_TOKEN':'secure-test-only-'+'v'*48,
                       'BOB_ARCHIVE_RECOVERY_PROOF_ONCE':'1'}), \
             patch.object(runner,'verify_restore_isolation',
                          return_value='separate-database-instance'), \
             patch.object(runner.archive,'export',side_effect=export), \
             patch.object(runner.archive,'restore_check',side_effect=verify) as check:
            receipt=runner.run('source','restore',d,drive)
        self.assertEqual(check.call_count,2)
        self.assertTrue(receipt['encryptionVerified'])
        self.assertEqual(receipt['encryptionVersion'],'aes-256-gcm-stream-v1')
        self.assertTrue(receipt['recoveryKeyVerified'])
        self.assertTrue(receipt['remoteDownloadVerified'])
        self.assertNotIn(original,drive.files['0'])
        self.assertTrue(drive.files['0'].startswith(b'BOBAES01'))
        self.assertTrue(drive.files['1'].startswith(b'{'))
        persisted=json.loads(drive.files['1'])
        self.assertTrue(persisted['encryptionVerified'])
        self.assertTrue(persisted['recoveryKeyVerified'])

    def test_encrypted_corrupted_remote_file_never_creates_restore_receipt(self):
        drive=FakeDrive(corrupt=True)
        payload=b"original"
        def export(dsn,path,**kw):
            Path(path).write_bytes(payload)
            return {'sha256':runner.archive.digest(path),'databaseBytes':123}
        def verify(path,checksum,dsn,**kw):
            if runner.archive.digest(path)!=checksum:
                raise ValueError('corrupt local evidence')
            return {'restoreVerified':True,'deletionPermitted':False}
        with tempfile.TemporaryDirectory() as d, \
             patch.dict('os.environ',{'BOB_ARCHIVE_ENCRYPT_BEFORE_UPLOAD':'1',
                       'PUSH_SERVICE_TOKEN':'secure-test-only-'+'v'*48}), \
             patch.object(runner,'verify_restore_isolation',
                          return_value='separate-database-instance'), \
             patch.object(runner.archive,'export',side_effect=export), \
             patch.object(runner.archive,'restore_check',side_effect=verify) as check:
            with self.assertRaises(ValueError):
                runner.run('source','restore',d,drive)
        self.assertEqual(check.call_count,1)
        self.assertEqual(len(drive.files),1)

    def test_restore_isolation_rejects_same_host_without_connection(self):
        import psycopg
        with patch.object(psycopg,'connect') as connect:
            with self.assertRaises(ValueError):
                runner.verify_restore_isolation('host=source dbname=live','host=source dbname=test')
            connect.assert_not_called()

    def test_restore_alias_rejected_and_separate_instance_accepted(self):
        import psycopg
        for target_address, expected in [('10.0.0.1',False),('10.0.0.2',True)]:
            conns=[]
            for address,name in [('10.0.0.1','live'),(target_address,'test')]:
                conn=MagicMock();conn.__enter__.return_value=conn
                conn.execute.return_value.fetchone.return_value=(address,5432,name,False)
                conns.append(conn)
            with patch.object(psycopg,'connect',side_effect=conns):
                if expected:
                    self.assertEqual(runner.verify_restore_isolation('host=source','host=target'),'separate-database-instance')
                else:
                    with self.assertRaises(ValueError):runner.verify_restore_isolation('host=source','host=alias')
            for conn in conns:
                conn.execute.assert_any_call('SET TRANSACTION READ ONLY')

    def test_isolation_failure_prevents_export(self):
        with tempfile.TemporaryDirectory() as d, patch.object(runner,'verify_restore_isolation',side_effect=ValueError('isolation')), patch.object(runner.archive,'export') as export:
            with self.assertRaisesRegex(ValueError,'isolation'):runner.run('source','restore',d,FakeDrive())
            export.assert_not_called()

    def test_quota_failure_prevents_export(self):
        drive=FakeDrive()
        with tempfile.TemporaryDirectory() as d, patch.object(drive,'preflight',side_effect=ValueError('quota')), patch.object(runner.archive,'export') as export:
            with self.assertRaisesRegex(ValueError,'quota'): runner.run('source','restore',d,drive)
            export.assert_not_called()


if __name__ == '__main__': unittest.main()
