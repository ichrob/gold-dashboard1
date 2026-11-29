import hashlib
import json
import tempfile
import unittest
from pathlib import Path
import zipfile

import evidence_archive
import external_archive_assembler as assembly


class ExternalArchiveAssemblyTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.src = self.root / 'staging'
        self.src.mkdir()
        self.dest = self.root / 'archive.zip'
        self.data = b'1\\tBob\\n2\\tTest\\n'.replace(b'\\t', b'\t').replace(b'\\n', b'\n')
        self.item = dict(file='0.copy', bytes=len(self.data), rows=2,
                         sha256=hashlib.sha256(self.data).hexdigest())
        self.manifest = dict(version=assembly.VERSION, scope=assembly.SCOPE,
                             evidenceDeleted=False, deletionPermitted=False,
                             restoreVerified=False, tables=[self.item])
        (self.src / '0.copy').write_bytes(self.data)

    def seal(self):
        raw = json.dumps(self.manifest).encode()
        (self.src / 'manifest.json').write_bytes(raw)
        return hashlib.sha256(raw).hexdigest()

    def test_contract(self):
        for name in ('VERSION', 'MAX_BYTES', 'MAX_RAW_BYTES', 'SEGMENT_BYTES'):
            self.assertEqual(getattr(assembly, name), getattr(evidence_archive, name))

    def test_roundtrip_and_no_overwrite(self):
        digest = self.seal()
        result = assembly.assemble(self.src, self.dest, digest)
        self.assertTrue(result['byteVerification'])
        self.assertFalse(result['restoreVerified'])
        self.assertFalse(result['deletionPermitted'])
        with zipfile.ZipFile(self.dest) as z:
            self.assertEqual(z.read('0.copy'), self.data)
        self.assertEqual(result['sha256'], hashlib.sha256(self.dest.read_bytes()).hexdigest())
        with self.assertRaises(FileExistsError):
            assembly.assemble(self.src, self.dest, digest)

    def test_changed_segment(self):
        digest = self.seal()
        (self.src / '0.copy').write_bytes(self.data + b'x')
        with self.assertRaises(ValueError):
            assembly.assemble(self.src, self.dest, digest)
        self.assertFalse(self.dest.exists())

    def test_path_traversal(self):
        self.item['file'] = '../escape'
        with self.assertRaises(ValueError):
            assembly.assemble(self.src, self.dest, self.seal())

    def test_symlink(self):
        digest = self.seal()
        target = self.root / 'target'
        target.write_bytes(self.data)
        (self.src / '0.copy').unlink()
        (self.src / '0.copy').symlink_to(target)
        with self.assertRaises(OSError):
            assembly.assemble(self.src, self.dest, digest)

    def test_wrong_digest(self):
        self.seal()
        with self.assertRaises(ValueError):
            assembly.assemble(self.src, self.dest, '0' * 64)


class ExternalHandoffTests(ExternalArchiveAssemblyTests):
    def _parts(self, corrupt=False, short=False):
        raw = (self.src / 'manifest.json').read_bytes()
        data = self.data
        class Parts:
            calls = 0
            def manifest(self):
                return raw
            def part(self, index, offset, length):
                self.calls += 1
                assert index == 0
                block = data[offset:offset + length]
                if short:
                    return block[:-1]
                if corrupt:
                    return b'x' + block[1:]
                return block
        return Parts()

    def test_receive_and_verify(self):
        import external_archive_handoff as handoff
        digest = self.seal()
        parts = self._parts()
        receipt = handoff.receive(parts, digest, self.dest)
        self.assertEqual(parts.calls, 1)
        self.assertTrue(receipt['byteVerification'])
        self.assertFalse(receipt['restoreVerified'])
        self.assertFalse(receipt['deletionPermitted'])

    def test_receive_corrupt_or_short(self):
        import external_archive_handoff as handoff
        digest = self.seal()
        for parts in (self._parts(corrupt=True), self._parts(short=True)):
            with self.assertRaises(ValueError):
                handoff.receive(parts, digest, self.dest)
            self.assertFalse(self.dest.exists())

    def test_manifest_pinned_before_fetch(self):
        import external_archive_handoff as handoff
        self.seal()
        parts = self._parts()
        with self.assertRaises(ValueError):
            handoff.receive(parts, '0' * 64, self.dest)
        self.assertEqual(parts.calls, 0)

    def test_reject_unbounded_pilot(self):
        import external_archive_handoff as handoff
        self.item['bytes'] = handoff.MAX_PILOT + 1
        digest = self.seal()
        parts = self._parts()
        with self.assertRaises(ValueError):
            handoff.receive(parts, digest, self.dest)
        self.assertEqual(parts.calls, 0)

    def test_transport_refuses_invalid_grant_and_paths(self):
        import time
        import external_archive_handoff as handoff
        now = int(time.time())
        with self.assertRaises(ValueError):
            handoff.HTTPSParts('../bad', 'x' * 43, expires_at=now + 60)
        with self.assertRaises(ValueError):
            handoff.HTTPSParts('a' * 32, 'x', expires_at=now + 60)
        with self.assertRaises(ValueError):
            handoff.HTTPSParts('a' * 32, 'x' * 43, expires_at=now - 1)
        parts = handoff.HTTPSParts('a' * 32, 'x' * 43, expires_at=now + 60)
        with self.assertRaises(ValueError):
            parts.part(0, 0, handoff.BLOCK + 1)
        with self.assertRaises(ValueError):
            parts.part(-1, 0, 1)
