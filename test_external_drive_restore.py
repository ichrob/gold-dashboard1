import hashlib
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
import zipfile

import drive_archive_encryption as sealing
import external_drive_restore as receiver


class DriveFixture:
    folder_id = 'fixture-folder'
    file_id = 'fixture-backup'

    def __init__(self, ciphertext):
        self.ciphertext = ciphertext
        self.reads = 0
        self.corrupt_second = False

    def download(self, file_id, destination, max_bytes):
        assert file_id == self.file_id and len(self.ciphertext) <= max_bytes
        self.reads += 1
        data = self.ciphertext
        if self.corrupt_second and self.reads == 2:
            data = data[:-1] + bytes([data[-1] ^ 1])
        Path(destination).write_bytes(data)


class ReceiverRestore(unittest.TestCase):
    def setUp(self):
        work = tempfile.TemporaryDirectory()
        self.addCleanup(work.cleanup)
        self.root = Path(work.name)
        self.key = 'test-receiver-only-' * 3
        self.env = patch.dict(os.environ, {'RENDER': '', 'RENDER_SERVICE_ID': '',
                                           'BOB_ARCHIVE_RECOVERY_ROOT_TOKEN': self.key})
        self.env.start()
        self.addCleanup(self.env.stop)

    def fixture(self, pg_version=180000):
        raw = b'1\n2\n'
        manifest = dict(version=receiver.archive.VERSION, postgresVersion=pg_version,
                        sourceDatabase='other_source', sourceSchema='public', createdAt='2026-12-06T00:00:00Z',
                        scope='reviewed-evidence-tables-not-full-database-backup',
                        tables=[dict(name='example', file='0.copy', columns=[['n', 'integer']],
                                     rows=2, bytes=len(raw), sha256=hashlib.sha256(raw).hexdigest())])
        plain, sealed = self.root/'archive.zip', self.root/'encrypted'
        with zipfile.ZipFile(plain, 'w') as bundle:
            bundle.writestr('manifest.json', json.dumps(manifest))
            bundle.writestr('0.copy', raw)
        checksum = receiver.archive.digest(plain)
        with patch.dict(os.environ, {'PUSH_SERVICE_TOKEN': self.key}):
            proof = sealing.seal(plain, sealed, checksum)
        drive = DriveFixture(sealed.read_bytes())
        binding = dict(driveFolderId=drive.folder_id, driveFileId=drive.file_id, archiveSha256=checksum)
        identity = (proof['ciphertextSha256'], proof['ciphertextBytes'], '1', None)
        return drive, binding, identity

    def test_second_corrupt_download_cannot_inherit_first_restore(self):
        drive, binding, identity = self.fixture()
        drive.corrupt_second = True
        with patch.object(receiver, '_identity', return_value=identity), patch.object(
                receiver.archive, 'restore_check', return_value=dict(restoreVerified=True,
                                                                     archiveSha256=binding['archiveSha256'])) as check:
            with self.assertRaisesRegex(ValueError, 'Remote object changed'):
                receiver.verify(drive, binding, self.root, database='receiver')
        self.assertEqual((drive.reads, check.call_count), (2, 1))

    def test_version_change_fails_even_with_unchanged_bytes(self):
        drive, binding, identity = self.fixture()
        with patch.object(receiver, '_identity', side_effect=[identity, (*identity[:2], '2', None)]), patch.object(
                receiver.archive, 'restore_check'):
            with self.assertRaisesRegex(ValueError, 'object changed'):
                receiver.verify(drive, binding, self.root, database='receiver')
        self.assertEqual(drive.reads, 1)

    @unittest.skipUnless(os.environ.get('BOB_TEST_DATABASE_URL'), 'requires isolated PostgreSQL')
    def test_two_independent_local_postgres_restores(self):
        import psycopg
        from psycopg.conninfo import conninfo_to_dict
        params = conninfo_to_dict(os.environ['BOB_TEST_DATABASE_URL'])
        with psycopg.connect(os.environ['BOB_TEST_DATABASE_URL']) as conn:
            drive, binding, identity = self.fixture(conn.info.server_version)
        with patch.object(receiver, '_identity', return_value=identity), patch.dict(os.environ, {
                'PGUSER': params['user'], 'PGPASSWORD': params.get('password', ''),
                'PGHOSTADDR': '192.0.2.1'}):
            receipt = receiver.verify(drive, binding, self.root, database=params['dbname'],
                                      port=int(params.get('port', 5432)))
        self.assertEqual((drive.reads, receipt['receiverRestoresVerified'], receipt['rows']), (2, 2, 2))
        self.assertTrue(receipt['recoveryKeyVerified'])
        self.assertFalse(receipt['deletionPermitted'])
