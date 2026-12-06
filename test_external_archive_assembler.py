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

    def _source_zip(self, *, corrupt=False):
        source = self.root / 'source.zip'
        data = b'1\t' + b'abcde' * 20000 + b'\n'
        item = dict(file='0.copy', bytes=len(data), rows=1,
                    sha256=hashlib.sha256(data).hexdigest())
        manifest = dict(self.manifest, tables=[item])
        with zipfile.ZipFile(source, 'w', zipfile.ZIP_STORED) as z:
            z.writestr('0.copy', data if not corrupt else b'x' + data[1:])
            z.writestr('manifest.json', json.dumps(manifest))
        return source, hashlib.sha256(source.read_bytes()).hexdigest(), data

    def test_recompress_verified_smaller_candidate_and_no_overwrite(self):
        source, digest, data = self._source_zip()
        result = assembly.recompress(source, self.dest, digest)
        self.assertTrue(result['candidatePublished'])
        self.assertTrue(result['byteVerification'])
        self.assertFalse(result['restoreVerified'])
        self.assertFalse(result['deletionPermitted'])
        self.assertGreater(result['savedBytes'], 0)
        with zipfile.ZipFile(source) as original, zipfile.ZipFile(self.dest) as candidate:
            self.assertEqual(candidate.read('manifest.json'), original.read('manifest.json'))
            self.assertEqual(candidate.read('0.copy'), data)
        self.assertEqual(hashlib.sha256(source.read_bytes()).hexdigest(), digest)
        self.assertEqual(hashlib.sha256(self.dest.read_bytes()).hexdigest(), result['sha256'])
        with self.assertRaises(FileExistsError):
            assembly.recompress(source, self.dest, digest)
        another = self.root / 'another.zip'
        same = assembly.recompress(self.dest, another, result['sha256'])
        self.assertEqual(same['status'], 'not-smaller')
        self.assertFalse(another.exists())

    def test_recompress_rejects_wrong_archive_or_segment_digest(self):
        source, digest, _ = self._source_zip(corrupt=True)
        for expected in ('0' * 64, digest):
            with self.assertRaises(ValueError):
                assembly.recompress(source, self.dest, expected)
            self.assertFalse(self.dest.exists())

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

    def test_changed_and_reordered_segments_only_fetch_changed_bytes(self):
        import external_archive_handoff as handoff
        previous = self.root / 'prior.zip'
        assembly.assemble(self.src, previous, self.seal())
        changed = b'new row with correction\n'
        self.manifest['tables'] = [
            dict(file='0.copy', bytes=len(changed), rows=1,
                 sha256=hashlib.sha256(changed).hexdigest()),
            dict(self.item, file='1.copy')]
        digest = self.seal()
        parts = self._parts()
        from unittest.mock import Mock
        parts.part = Mock(return_value=changed)
        receipt = handoff.receive(parts, digest, self.dest, previous_archive=previous)
        parts.part.assert_called_once_with(0, 0, len(changed))
        self.assertEqual((receipt['reusedSegments'], receipt['fetchedSegmentBytes']),
                         (1, len(changed)))
        with zipfile.ZipFile(self.dest) as output:
            self.assertEqual(output.read('1.copy'), self.data)
            self.assertEqual(output.read('0.copy'), changed)
        retry = self._parts()
        receipt = handoff.receive(retry, digest, self.root / 'retry.zip', previous_archive=self.dest)
        self.assertEqual((retry.calls, receipt['fetchedSegmentBytes']), (0, 0))

    def test_corrupt_previous_segment_cannot_be_published(self):
        import external_archive_handoff as handoff
        digest = self.seal()
        previous = self.root / 'bad.zip'
        with zipfile.ZipFile(previous, 'w') as z:
            z.writestr('0.copy', b'x' * len(self.data))
            z.writestr('manifest.json', (self.src / 'manifest.json').read_bytes())
        with self.assertRaises(ValueError):
            handoff.receive(self._parts(), digest, self.dest, previous_archive=previous)
        self.assertFalse(self.dest.exists())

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


class FullArchiveDeltaTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.old = self.root / 'old'
        self.delta = self.root / 'delta'
        self.old.mkdir()
        self.delta.mkdir()
        self.base = self.root / 'base.zip'
        self.dest = self.root / 'next.zip'
        self.unchanged = b'id1\\told\\n'.replace(b'\\t', b'\t').replace(b'\\n', b'\n')
        self.changed = b'id2\tcorrected\n'
        self.deleted = b'id3\tdeleted\n'
        self.previous_manifest = self.manifest('2026-12-05T00:00:00+00:00', [
            self.segment('a', 0, 0, self.unchanged),
            self.segment('b', 0, 1, b'id2\toriginal\n'),
            self.segment('c', 0, 2, self.deleted)])
        for i, content in enumerate((self.unchanged, b'id2\toriginal\n', self.deleted)):
            (self.old / f'{i}.copy').write_bytes(content)
        digest = self.write_manifest(self.old, self.previous_manifest)
        self.base_hash = assembly.assemble(self.old, self.base, digest)['sha256']
        # New authoritative snapshot: correction, unchanged segment moved to
        # another member number, removed table. No assumption about timestamps.
        self.current = self.manifest('2026-12-06T00:00:00+00:00', [
            self.segment('b', 0, 0, self.changed),
            self.segment('a', 0, 1, self.unchanged)])
        self.current['absentTables'] = ['c']
        (self.delta / '0.copy').write_bytes(self.changed)

    @staticmethod
    def segment(name, segment, i, data, columns=None):
        return dict(name=name, segment=segment, file=f'{i}.copy',
                    columns=columns or [['id', 'text'], ['payload', 'text']],
                    bytes=len(data), rows=data.count(b'\n'),
                    sha256=hashlib.sha256(data).hexdigest())

    @staticmethod
    def manifest(stamp, tables):
        return dict(version=assembly.VERSION, scope=assembly.SCOPE,
                    evidenceDeleted=False, deletionPermitted=False,
                    restoreVerified=False, sourceDatabase='db',
                    sourceSchema='public', postgresVersion=180001,
                    createdAt=stamp, tables=tables)

    @staticmethod
    def write_manifest(path, manifest):
        raw = json.dumps(manifest).encode()
        (path / 'manifest.json').write_bytes(raw)
        return hashlib.sha256(raw).hexdigest()

    def build(self, **kw):
        return assembly.assemble_delta(
            self.delta, self.dest, self.write_manifest(self.delta, self.current),
            previous_archive=self.base,
            expected_previous_sha256=kw.get('base_hash', self.base_hash))

    def test_corrected_removed_and_reordered_segments(self):
        result = self.build()
        self.assertEqual(result['reusedSegments'], 1)
        self.assertEqual(result['deltaSegmentBytes'], len(self.changed))
        self.assertIsNone(result['sourceCopyAvoidedBytes'])
        self.assertFalse(result['completeSourceProof'])
        self.assertFalse(result['restoreVerified'])
        self.assertFalse(result['deletionPermitted'])
        with zipfile.ZipFile(self.dest) as z:
            self.assertEqual(z.namelist(), ['0.copy', '1.copy', 'manifest.json'])
            self.assertEqual(z.read('0.copy'), self.changed)
            self.assertEqual(z.read('1.copy'), self.unchanged)
        self.assertEqual(hashlib.sha256(self.base.read_bytes()).hexdigest(), self.base_hash)
        with self.assertRaises(FileExistsError):
            self.build()

    def test_omitting_table_from_selection_is_not_a_source_deletion(self):
        self.current['absentTables'] = []
        with self.assertRaisesRegex(ValueError, 'Incompatible source snapshot'):
            self.build()
        self.assertFalse(self.dest.exists())

    def test_conflicting_table_inventories_fail_closed(self):
        for field, names in [('absentTables', ['a', 'c']), ('excludedTables', ['c']),
                             ('absentTables', ['c', 'c'])]:
            with self.subTest(field=field, names=names):
                manifest = dict(self.current, **{field: names})
                with self.assertRaisesRegex(ValueError, 'table coverage'):
                    assembly._snapshot_identity(manifest)

    def test_missing_changed_segment_fails_closed(self):
        (self.delta / '0.copy').unlink()
        with self.assertRaises(ValueError):
            self.build()
        self.assertFalse(self.dest.exists())

    def test_same_bytes_different_table_or_schema_cannot_reuse(self):
        item = self.current['tables'][1]
        for change in ({'name': 'other'}, {'columns': [['id', 'text'], ['payload', 'jsonb']]}):
            old = dict(item)
            item.update(change)
            with self.assertRaises(ValueError):
                self.build()
            self.assertFalse(self.dest.exists())
            item.clear()
            item.update(old)

    def test_incompatible_source_or_time_and_wrong_base_hash(self):
        for key, value in (('sourceDatabase', 'different'), ('postgresVersion', 170000),
                           ('createdAt', '2026-12-04T00:00:00+00:00'),
                           ('createdAt', '2026-12-06T00:00:00')):
            old = self.current[key]
            self.current[key] = value
            with self.assertRaises(ValueError):
                self.build()
            self.current[key] = old
        with self.assertRaises(ValueError):
            self.build(base_hash='0'*64)
        self.assertFalse(self.dest.exists())

    def test_corrupt_delta_and_unexpected_member(self):
        (self.delta / '0.copy').write_bytes(b'x' + self.changed[1:])
        with self.assertRaises(ValueError):
            self.build()
        (self.delta / '0.copy').write_bytes(self.changed)
        (self.delta / '2.copy').write_bytes(self.deleted)
        with self.assertRaises(ValueError):
            self.build()
        self.assertFalse(self.dest.exists())

    def test_bad_segment_inventory(self):
        self.current['tables'][1]['segment'] = 7
        with self.assertRaises(ValueError):
            self.build()
        self.assertFalse(self.dest.exists())


    def _large_pair(self):
        stable = b''.join(str(i).encode() + b'\t' +
                          hashlib.sha256(str(i).encode()).hexdigest().encode() + b'\n'
                          for i in range(2000))
        before = self.root / 'before'
        after = self.root / 'after'
        before.mkdir()
        after.mkdir()
        paths = []
        for i, (directory, row) in enumerate(((before, b'x\told\n'), (after, b'x\tnew\n'))):
            items = [self.segment('stable', 0, 0, stable), self.segment('mutable', 0, 1, row)]
            for j, value in enumerate((stable, row)):
                (directory / f'{j}.copy').write_bytes(value)
            digest = self.write_manifest(directory, self.manifest(
                f'2026-12-0{5+i}T00:00:00+00:00', items))
            path = self.root / f'large-{i}.zip'
            result = assembly.assemble(directory, path, digest)
            paths.append((path, result['sha256']))
        return paths

    def test_delta_package_saves_bytes_and_reconstructs_exact_current_manifest(self):
        (base, base_hash), (current, current_hash) = self._large_pair()
        package = self.root / 'delta-package.zip'
        result = assembly.prepare_delta_package(base, current, package,
            expected_previous_sha256=base_hash, expected_current_sha256=current_hash)
        self.assertTrue(result['candidatePublished'])
        self.assertGreater(result['savedBytes'], 0)
        self.assertEqual(result['changedSegments'], 1)
        self.assertEqual(result['changedSegmentBytes'], len(b'x\tnew\n'))
        self.assertFalse(result['restoreVerified'])
        with zipfile.ZipFile(package) as z:
            self.assertEqual(z.namelist(), ['1.copy', 'manifest.json', 'delta.json'])
        restored = assembly.restore_delta_package(package, self.dest,
            expected_package_sha256=result['sha256'],
            expected_manifest_sha256=result['manifestSha256'],
            previous_archive=base, expected_previous_sha256=base_hash)
        with zipfile.ZipFile(current) as source, zipfile.ZipFile(self.dest) as rebuilt:
            self.assertEqual(source.namelist(), rebuilt.namelist())
            for name in source.namelist():
                self.assertEqual(source.read(name), rebuilt.read(name))
        self.assertFalse(restored['deletionPermitted'])
        self.assertIsNone(restored['sourceCopyAvoidedBytes'])
        self.assertEqual(hashlib.sha256(base.read_bytes()).hexdigest(), base_hash)
        self.assertEqual(hashlib.sha256(current.read_bytes()).hexdigest(), current_hash)

    def test_delta_package_requires_pinned_base_current_and_package(self):
        (base, base_hash), (current, current_hash) = self._large_pair()
        package = self.root / 'delta-package.zip'
        for a, b in (('0'*64, current_hash), (base_hash, '0'*64)):
            with self.assertRaises(ValueError):
                assembly.prepare_delta_package(base, current, package,
                    expected_previous_sha256=a, expected_current_sha256=b)
            self.assertFalse(package.exists())
        result = assembly.prepare_delta_package(base, current, package,
            expected_previous_sha256=base_hash, expected_current_sha256=current_hash)
        for a, b, c in (('0'*64, result['manifestSha256'], base_hash),
                        (result['sha256'], '0'*64, base_hash),
                        (result['sha256'], result['manifestSha256'], '0'*64)):
            with self.assertRaises(ValueError):
                assembly.restore_delta_package(package, self.dest,
                    expected_package_sha256=a, expected_manifest_sha256=b,
                    previous_archive=base, expected_previous_sha256=c)
            self.assertFalse(self.dest.exists())

    def test_delta_package_rejects_missing_correction_even_if_bundle_is_rehashed(self):
        (base, base_hash), (current, current_hash) = self._large_pair()
        package = self.root / 'delta-package.zip'
        result = assembly.prepare_delta_package(base, current, package,
            expected_previous_sha256=base_hash, expected_current_sha256=current_hash)
        bad = self.root / 'bad-package.zip'
        with zipfile.ZipFile(package) as src, zipfile.ZipFile(bad, 'w') as out:
            for name in ('manifest.json', 'delta.json'):
                out.writestr(name, src.read(name))
        with self.assertRaises(ValueError):
            assembly.restore_delta_package(bad, self.dest,
                expected_package_sha256=hashlib.sha256(bad.read_bytes()).hexdigest(),
                expected_manifest_sha256=result['manifestSha256'],
                previous_archive=base, expected_previous_sha256=base_hash)
        self.assertFalse(self.dest.exists())
