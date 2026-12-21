"""Offline orchestration candidate for an already encrypted, authenticated snapshot.

No production factory, scheduler, cloud credentials or network access. Adapters
are test doubles until an independently authorized host, scoped key, complete
source proof, cost reservation and private transport have been reviewed.
"""
import hashlib
import os
from pathlib import Path
import re
import shutil
import stat
import tempfile
import zipfile

import evidence_archive as archive
import external_archive_assembler as assembler


def _hex(value):
    if not isinstance(value, str) or not re.fullmatch(r'[0-9a-f]{64}', value):
        raise ValueError('Pinned SHA256 required')


def _private_workspace(root):
    root = Path(root)
    mode = root.lstat()
    if not stat.S_ISDIR(mode.st_mode) or mode.st_uid != os.getuid() or mode.st_mode & 0o077:
        raise ValueError('Private owner-only scratch required')
    return root


def _open_checked(path, pin):
    _hex(pin)
    with assembler._open_regular(path) as f:
        h = hashlib.sha256()
        size = 0
        while block := f.read(1024 * 1024):
            size += len(block)
            if size > archive.MAX_BYTES + 36:
                raise ValueError('Ciphertext exceeds archive limit')
            h.update(block)
        if not size or h.hexdigest() != pin:
            raise ValueError('Ciphertext checksum mismatch')
    return size


def _inspect_zip(path, archive_sha, manifest_sha):
    _hex(archive_sha)
    _hex(manifest_sha)
    if archive.digest(path) != archive_sha or Path(path).stat().st_size > archive.MAX_BYTES:
        raise ValueError('Original archive mismatch')
    with zipfile.ZipFile(path) as z:
        if len(z.namelist()) != len(set(z.namelist())):
            raise ValueError('Duplicate members')
        if z.getinfo('manifest.json').file_size > assembler.MAX_MANIFEST:
            raise ValueError('Oversized manifest')
        m = assembler._manifest(z.read('manifest.json'), manifest_sha)
        if set(z.namelist()) != {'manifest.json'} | {t['file'] for t in m['tables']}:
            raise ValueError('Unexpected archive members')
        for item in m['tables']:
            if z.getinfo(item['file']).file_size != item['bytes']:
                raise ValueError('Incorrect segment length')
            with z.open(item['file']) as stream:
                assembler._copy_checked(stream, None, item)
    return m


def _check_proof(proof, archive_sha, manifest_sha, manifest):
    expected = dict(archiveSha256=archive_sha, manifestSha256=manifest_sha,
                    restoreVerified=True, evidenceDeleted=False, deletionPermitted=False,
                    scope=manifest['scope'], segments=len(manifest['tables']),
                    rows=sum(t['rows'] for t in manifest['tables']))
    for k, v in expected.items():
        if type(proof.get(k)) is not type(v) or proof[k] != v:
            raise ValueError('Incomplete restore proof: ' + k)


def exercise(*, staged_ciphertext, ciphertext_sha, archive_sha, manifest_sha,
             scratch, unseal, restore, store, independent_recovery):
    """Run only through injected test adapters; receipt is marked nonproductive.

    A first temporary PostgreSQL restore precedes final storage. A fresh readback
    is authenticated independently, decrypted into separate scratch, then
    checked again. No plaintext ever goes to the storage adapter. Original
    stage is opened read-only and never deleted. The live adapter is absent.
    """
    root = _private_workspace(scratch)
    _hex(ciphertext_sha)
    _hex(archive_sha)
    _hex(manifest_sha)
    # Make an immutable-to-other-users local copy of the input before any
    # adapter can see it. Always pin the copied bytes; reject changes.
    size = _open_checked(staged_ciphertext, ciphertext_sha)
    if shutil.disk_usage(root).free < size * 4 + 256 * 1024 * 1024:
        raise ValueError("Insufficient private archive scratch; PostgreSQL disk separately required")
    with tempfile.TemporaryDirectory(prefix='stage-', dir=root) as temp:
        temp = Path(temp)
        cipher = temp / 'staged.aesgcm'
        with assembler._open_regular(staged_ciphertext) as src, cipher.open('xb') as dst:
            os.chmod(cipher, 0o600)
            remaining = size
            while remaining:
                block = src.read(min(remaining, 1024 * 1024))
                if not block:
                    raise ValueError('Truncated stage')
                dst.write(block)
                remaining -= len(block)
            if src.read(1):
                raise ValueError('Growing stage')
        if _open_checked(cipher, ciphertext_sha) != size:
            raise ValueError('Invalid stage copy')
        first = temp / 'before-upload.zip'
        unseal(cipher, first, archive_sha)
        manifest = _inspect_zip(first, archive_sha, manifest_sha)
        first_proof = restore(first, archive_sha)
        _check_proof(first_proof, archive_sha, manifest_sha, manifest)
        # Recheck stage bytes after first restore before publishing ciphertext.
        _open_checked(cipher, ciphertext_sha)
        file_id = store.upload_ciphertext(cipher, ciphertext_sha)
        downloaded = temp / 'fresh-readback.aesgcm'
        store.download_ciphertext(file_id, downloaded, max_bytes=size)
        if _open_checked(downloaded, ciphertext_sha) != size:
            raise ValueError('Incorrect readback byte count')
        if independent_recovery(downloaded, archive_sha) is not True:
            raise ValueError('Independent recovery proof missing')
        second = temp / 'after-download.zip'
        unseal(downloaded, second, archive_sha)
        _inspect_zip(second, archive_sha, manifest_sha)
        second_proof = restore(second, archive_sha)
        _check_proof(second_proof, archive_sha, manifest_sha, manifest)
        return dict(status='offline-candidate-only', productionAccepted=False,
                    completeSourceProof=False, deletionPermitted=False,
                    evidenceDeleted=False, simulatedRestoreChecksPassed=2,
                    archiveSha256=archive_sha, manifestSha256=manifest_sha,
                    ciphertextBytes=size, logicalCopyBytes=sum(t['bytes'] for t in manifest['tables']),
                    simulatedLocalRestore=True, simulatedRemoteRestore=True)


def build_live_runner(*args, **kwargs):
    raise RuntimeError('Live runner not configured: independent cost, host, source and access gates required')

# This module is a test-only copy of the pinned offline staging candidate.
# It has no live storage/runner factory, no deployment hooks, and no credentials.
# The integration suite below uses only the isolated existing CI PostgreSQL
# service with fresh synthetic databases. The exact DSN must match the CI job.
import unittest
import uuid
from unittest.mock import patch
import drive_archive_encryption as sealing

TEST_DSN = 'postgresql://postgres:ci-test-only@localhost:5432/bob_auth_test'


class _LocalCipherStore:
    def __init__(self, root, events, corrupt=False):
        self.path = root / 'test-cipher-store.aesgcm'
        self.events = events
        self.corrupt = corrupt

    def upload_ciphertext(self, path, checksum):
        self.events.append('upload')
        with Path(path).open('rb') as src:
            if src.read(len(sealing.MAGIC)) != sealing.MAGIC:
                raise AssertionError('Expected AES-GCM ciphertext')
        _open_checked(path, checksum)
        shutil.copyfile(path, self.path)
        self.path.chmod(0o600)
        return 'fixture'

    def download_ciphertext(self, file_id, path, *, max_bytes):
        self.events.append('download')
        if file_id != 'fixture' or self.path.stat().st_size > max_bytes:
            raise AssertionError('Wrong fixture or byte budget')
        shutil.copyfile(self.path, path)
        Path(path).chmod(0o600)
        if self.corrupt:
            with Path(path).open('r+b') as f:
                f.seek(-1, 2)
                old = f.read(1)
                f.seek(-1, 2)
                f.write(bytes([old[0] ^ 1]))


@unittest.skipUnless(os.environ.get('CI') == 'true' and
                     os.environ.get('BOB_TEST_DATABASE_URL') == TEST_DSN,
                     'Requires the exact ephemeral CI database')
class ExternalDoubleRestorePG(unittest.TestCase):
    """Actual PostgreSQL export and independent temporary COPY roundtrips."""
    def setUp(self):
        import psycopg
        from psycopg import sql
        from psycopg.conninfo import make_conninfo
        self.psycopg = psycopg
        self.sql = sql
        suffix = uuid.uuid4().hex[:16]
        self.name_source = 'bob_test_extsrc_' + suffix
        self.name_target = 'bob_test_extdst_' + suffix
        self.created = []
        self.addCleanup(self.drop_fixtures)
        with psycopg.connect(TEST_DSN, autocommit=True) as admin:
            if admin.info.dbname != 'bob_auth_test' or admin.info.host not in ('localhost','127.0.0.1'):
                raise AssertionError('Refusing a non-CI database')
            for db in (self.name_source, self.name_target):
                admin.execute(sql.SQL('CREATE DATABASE {}').format(sql.Identifier(db)))
                self.created.append(db)
        self.source = make_conninfo(TEST_DSN, dbname=self.name_source)
        self.target = make_conninfo(TEST_DSN, dbname=self.name_target)
        with psycopg.connect(self.source) as conn:
            conn.execute('CREATE TABLE fixture (id integer, value text, qty numeric(20,6), raw bytea, stamp timestamp with time zone, doc jsonb)')
            conn.execute("INSERT INTO fixture VALUES (1, %s, 1234.567890, %s, '2026-12-21 11:24:00+01', %s::jsonb), (2, NULL, -0.000001, NULL, NULL, NULL), (3, %s, 0, %s, '2026-12-21 12:24:00+01', %s::jsonb)",
                         ('\\nline\tSYNTHETIC ä', b'\x00\xff', '{"fixture":true,"x":[1,2]}',
                          'tab\tbackslash\\newline\n', b'\x01\x02', '{"fixture":false}'))
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.scratch = self.root / 'scratch'
        self.scratch.mkdir(mode=0o700)
        self.stage = self.root / 'staged.aesgcm'
        self.original = self.root / 'original.zip'
        self.events = []
        self.env = patch.dict(os.environ, {
            'PUSH_SERVICE_TOKEN': 'fixture-only-not-a-production-token-'+'x'*48,
            'BOB_ARCHIVE_RECOVERY_ROOT_TOKEN': 'fixture-only-not-a-production-token-'+'x'*48})
        self.env.start()
        self.addCleanup(self.env.stop)
        self.result = archive.export(self.source, self.original, tables={'fixture'})
        self.seal = sealing.seal(self.original, self.stage, self.result['sha256'])

    def drop_fixtures(self):
        with self.psycopg.connect(TEST_DSN, autocommit=True) as admin:
            for db in self.created:
                if not re.fullmatch(r'bob_test_ext(?:src|dst)_[0-9a-f]{16}', db):
                    raise AssertionError('Refusing non-fixture cleanup')
                admin.execute(self.sql.SQL('DROP DATABASE {}').format(self.sql.Identifier(db)))

    def restore(self, path, checksum):
        self.events.append('restore')
        proof = archive.restore_check(path, checksum, self.target)
        self.assertTrue(proof['restoreVerified'])
        self.assertEqual(proof['rows'], 3)
        self.assertEqual(proof['restoreIsolation'], 'separate-database')
        self.assertFalse(proof['deletionPermitted'])
        return proof

    def recover(self, path, checksum):
        self.events.append('escrow')
        return sealing.verify_recovery(path, checksum)['recoveryKeyVerified']

    def candidate(self, corrupt=False):
        return exercise(staged_ciphertext=self.stage, ciphertext_sha=self.seal['ciphertextSha256'],
                        archive_sha=self.result['sha256'], manifest_sha=self.result['manifestSha256'],
                        scratch=self.scratch, unseal=sealing.unseal, restore=self.restore,
                        store=_LocalCipherStore(self.root, self.events, corrupt=corrupt),
                        independent_recovery=self.recover)

    def test_real_double_restore_cipher_local_readback(self):
        proof = self.candidate()
        self.assertEqual(self.events, ['restore','upload','download','escrow','restore'])
        self.assertEqual(proof['simulatedRestoreChecksPassed'], 2)
        self.assertFalse(proof['productionAccepted'])
        self.assertFalse(proof['completeSourceProof'])
        self.assertEqual(archive.digest(self.stage), self.seal['ciphertextSha256'])
        with self.psycopg.connect(self.source) as source:
            self.assertEqual(source.execute('SELECT count(*) FROM fixture').fetchone(), (3,))
        with self.psycopg.connect(self.target) as target:
            self.assertEqual(target.execute("SELECT count(*) FROM pg_tables WHERE schemaname='public'").fetchone(), (0,))
        self.assertEqual(list(self.scratch.iterdir()), [])
        print('BOB_EXTERNAL_DOUBLE_RESTORE_SYNTHETIC_SQL_2_OF_2_OK', flush=True)

    def test_corrupt_cipher_rejects_second_sql_restore(self):
        with self.assertRaisesRegex(ValueError, 'Ciphertext checksum mismatch'):
            self.candidate(corrupt=True)
        self.assertEqual(self.events, ['restore','upload','download'])
        self.assertEqual(archive.digest(self.stage), self.seal['ciphertextSha256'])
        print('BOB_EXTERNAL_DOUBLE_RESTORE_CORRUPTION_REJECTED_OK', flush=True)
