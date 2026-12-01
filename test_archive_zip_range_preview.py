import gzip
import hashlib
from pathlib import Path
import tempfile
import unittest
import zipfile

import archive_zip_range_preview as p


class ZipRangePreviewTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        common = b''.join(hashlib.sha256(str(i).encode()).digest() for i in range(400))
        self.old, self.base = self.root/'old.zip', self.root/'base.zip'
        for path, different in ((self.old, b'old'), (self.base, b'new')):
            with zipfile.ZipFile(path, 'w', zipfile.ZIP_DEFLATED) as z:
                z.writestr('common', common)
                z.writestr('different', different)
        self.oh, self.bh = p.digest(self.old).hex(), p.digest(self.base).hex()

    def test_preview_reconstructs_without_mutation(self):
        before = self.old.read_bytes(), self.base.read_bytes()
        result = p.preview(self.old, self.base, self.oh, self.bh, self.root)
        self.assertTrue(result['localReconstructionVerified'])
        self.assertEqual(result['matchedMembers'], 1)
        self.assertGreater(result['estimatedNetBytes'], 0)
        self.assertFalse(result['deletionPermitted'])
        self.assertEqual(result['physicalBytesFreed'], 0)
        self.assertEqual(before, (self.old.read_bytes(), self.base.read_bytes()))
        self.assertEqual(set(self.root.iterdir()), {self.old, self.base})

    def test_wrong_receipt(self):
        with self.assertRaisesRegex(ValueError, 'hash mismatch'):
            p.preview(self.old, self.base, '0'*64, self.bh, self.root)

    def test_invalid_recipe_commands_never_publish(self):
        recipe, target = self.root/'recipe.gz', self.root/'result.zip'
        header = p.HEADER.pack(p.MAGIC, self.old.stat().st_size,
                               self.base.stat().st_size,
                               bytes.fromhex(self.oh), bytes.fromhex(self.bh))
        for command in (p.COMMAND.pack(1, self.base.stat().st_size, 1),
                        p.COMMAND.pack(0, 0, self.old.stat().st_size+1),
                        p.COMMAND.pack(2, 0, 1),
                        p.COMMAND.pack(0, 0, 1)):
            with self.subTest(command=command):
                recipe.write_bytes(gzip.compress(header+command))
                with self.assertRaises(ValueError):
                    p.restore(recipe, self.base, target, self.oh, self.bh)
                self.assertFalse(target.exists())

    def test_wrong_base_and_existing_destination(self):
        target = self.root/'result.zip'
        target.write_bytes(b'keep')
        with self.assertRaises(ValueError):
            p.restore(self.root/'missing.gz', self.base, target, self.oh, self.bh)
        self.assertEqual(target.read_bytes(), b'keep')
        with self.assertRaises(ValueError):
            p.restore(self.root/'missing.gz', self.old, self.root/'absent.zip', self.oh, self.bh)


if __name__ == '__main__':
    unittest.main()
