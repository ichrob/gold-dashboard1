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
