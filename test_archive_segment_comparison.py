import hashlib
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
import zipfile

from archive_segment_comparison import compare
from evidence_archive import VERSION


class SegmentComparisonTests(unittest.TestCase):
    def setUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)

    def snapshot(self, name, values, *, schema='public', column='v', corrupt=False):
        path = self.root / name
        items = []
        with zipfile.ZipFile(path, 'w', zipfile.ZIP_DEFLATED) as archive:
            for index, value in enumerate(values):
                member = f'{index}.copy'
                archive.writestr(member, value)
                items.append(dict(name='events', columns=[[column,'text']], file=member,
                                  bytes=len(value), rows=value.count(b'\n'),
                                  sha256='0'*64 if corrupt else hashlib.sha256(value).hexdigest()))
            archive.writestr('manifest.json', json.dumps(dict(version=VERSION, tables=items,
                scope='test', sourceDatabase='sample', sourceSchema=schema, postgresVersion=160000)))
        return path, hashlib.sha256(path.read_bytes()).hexdigest()

    def test_matches_multiplicity_and_measures_compression(self):
        old = self.snapshot('old', [b'a\n', b'b\n'])
        new = self.snapshot('new', [b'x\n', b'a\n', b'a\n'])
        report = compare(*old, *new, benchmark=True)
        self.assertEqual(report['matchedSegments'], 1)
        self.assertEqual(report['currentSegments'], 3)
        self.assertEqual(report['currentCompressedPayloadBytes'], 3*report['matchedCompressedPayloadBytes'])
        self.assertEqual(set(report['deflatePayloadBytes']), {1,3})

    def test_rejects_wrong_receipt_scope_or_manifest(self):
        old = self.snapshot('old', [b'a\n'])
        for new in ((old[0], 'f'*64), old, self.snapshot('other', [b'a\n'],schema='other'),
                    self.snapshot('broken', [b'c\n'],corrupt=True)):
            with self.assertRaises(ValueError):
                compare(*old, *new)
        self.assertEqual(compare(*old, *self.snapshot('changed', [b'a\n'], column='changed'))['matchedSegments'], 0)
