"""Offline assembly of authenticated Bob COPY segments; no network or SQL.
The caller must obtain the manifest SHA-256 through a trusted channel.
This stages a ZIP only, not an independent database restore or deletion proof.
"""
import hashlib
from datetime import datetime
import json
import os
from pathlib import Path
import re
import stat
import tempfile
import zipfile

VERSION = 'bob-evidence-archive-v3'
SCOPE = 'reviewed-evidence-tables-not-full-database-backup'
MAX_BYTES = 512 * 1024 * 1024
MAX_RAW_BYTES = 4 * 1024 * 1024 * 1024
SEGMENT_BYTES = 32 * 1024 * 1024
MAX_MANIFEST = 2 * 1024 * 1024
BLOCK = 1024 * 1024


def _hex(s):
    return isinstance(s, str) and re.fullmatch(r'[a-f0-9]{64}', s) is not None


def _open_regular(path):
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    try:
        if not stat.S_ISREG(os.fstat(fd).st_mode):
            raise ValueError('Not a regular staging file')
        return os.fdopen(fd, 'rb')
    except BaseException:
        os.close(fd)
        raise


def _manifest(raw, expected):
    if not _hex(expected) or hashlib.sha256(raw).hexdigest() != expected:
        raise ValueError('Manifest digest mismatch')
    m = json.loads(raw)
    if (not isinstance(m, dict) or m.get('version') != VERSION
            or m.get('scope') != SCOPE
            or any(m.get(k) is not False for k in
                   ('evidenceDeleted', 'deletionPermitted', 'restoreVerified'))
            or not isinstance(m.get('tables'), list) or not m['tables']):
        raise ValueError('Invalid manifest')
    total = 0
    for i, item in enumerate(m['tables']):
        if (not isinstance(item, dict) or item.get('file') != f'{i}.copy'
                or type(item.get('bytes')) is not int
                or not 0 <= item['bytes'] <= SEGMENT_BYTES
                or type(item.get('rows')) is not int
                or not 0 <= item['rows'] <= item['bytes']
                or not _hex(item.get('sha256'))):
            raise ValueError('Invalid segment')
        total += item['bytes']
        if total > MAX_RAW_BYTES:
            raise ValueError('Raw byte limit')
    return m


def _copy_checked(src, out, item):
    digest = hashlib.sha256()
    size = rows = 0
    last = b''
    while block := src.read(BLOCK):
        size += len(block)
        if size > item['bytes']:
            raise ValueError('Segment exceeds manifest')
        rows += block.count(b'\n')
        digest.update(block)
        last = block[-1:]
        if out is not None:
            out.write(block)
    if (size != item['bytes'] or rows != item['rows']
            or digest.hexdigest() != item['sha256']
            or (size and last != b'\n')):
        raise ValueError('Segment proof mismatch')


def _publish(candidate, destination):
    if hasattr(os, 'link'):
        os.link(candidate, destination)
    else:
        # Android: atomic rename, never replace an existing target.
        import ctypes
        libc = ctypes.CDLL(None, use_errno=True)
        rename = libc.renameat2
        rename.argtypes = [ctypes.c_int, ctypes.c_char_p, ctypes.c_int,
                           ctypes.c_char_p, ctypes.c_uint]
        rename.restype = ctypes.c_int
        if rename(-100, os.fsencode(candidate), -100, os.fsencode(destination), 1):
            error = ctypes.get_errno()
            raise OSError(error, os.strerror(error), str(destination))


def _assemble_checked(raw, m, destination, open_segment, before_publish=None):
    """Shared bounded builder for complete or delta staging."""
    destination = Path(destination)
    if destination.exists() or destination.is_symlink():
        raise FileExistsError(destination)
    with tempfile.TemporaryDirectory(dir=destination.parent) as tmp:
        candidate = Path(tmp) / 'archive.zip'
        with zipfile.ZipFile(candidate, 'w', zipfile.ZIP_DEFLATED,
                             compresslevel=6) as z:
            for item in m['tables']:
                with open_segment(item) as src, z.open(item['file'], 'w') as out:
                    _copy_checked(src, out, item)
                if candidate.stat().st_size > MAX_BYTES:
                    raise ValueError('Compressed byte limit')
            z.writestr('manifest.json', raw)
        if candidate.stat().st_size > MAX_BYTES:
            raise ValueError('Compressed byte limit')
        with zipfile.ZipFile(candidate) as z:
            if z.namelist() != [x['file'] for x in m['tables']] + ['manifest.json']:
                raise ValueError('ZIP inventory mismatch')
            if z.read('manifest.json') != raw:
                raise ValueError('ZIP manifest mismatch')
            for item in m['tables']:
                with z.open(item['file']) as src:
                    _copy_checked(src, None, item)
        os.chmod(candidate, 0o600)
        size = candidate.stat().st_size
        with candidate.open('rb') as stream:
            digest = hashlib.file_digest(stream, 'sha256').hexdigest()
        if before_publish is not None:
            before_publish()
        _publish(candidate, destination)
    return dict(sha256=digest, archiveBytes=size,
                sourceBytes=sum(x['bytes'] for x in m['tables']),
                segments=len(m['tables']), byteVerification=True,
                restoreVerified=False, evidenceDeleted=False,
                deletionPermitted=False)


def _staged_manifest(staging, expected_manifest_sha256):
    with _open_regular(Path(staging) / 'manifest.json') as f:
        raw = f.read(MAX_MANIFEST + 1)
    if len(raw) > MAX_MANIFEST:
        raise ValueError('Manifest too large')
    return raw, _manifest(raw, expected_manifest_sha256)


def assemble(staging, destination, expected_manifest_sha256):
    """Compress in bounded blocks; verify ZIP; publish without overwrite."""
    staging = Path(staging)
    raw, m = _staged_manifest(staging, expected_manifest_sha256)
    return _assemble_checked(raw, m, destination,
                             lambda item: _open_regular(staging / item['file']))


def _segment_identity(item):
    name, columns = item.get('name'), item.get('columns')
    if (not isinstance(name, str) or not name or not isinstance(columns, list)
            or not columns or any(not isinstance(c, list) or len(c) != 2
                or any(not isinstance(v, str) or not v for v in c) for c in columns)
            or len({c[0] for c in columns}) != len(columns)):
        raise ValueError('Missing table or schema identity')
    return (name, tuple(map(tuple, columns)), item['bytes'],
            item['rows'], item['sha256'])


def _snapshot_identity(m):
    source = m.get('sourceDatabase'), m.get('sourceSchema'), m.get('postgresVersion')
    if (not all(isinstance(v, str) and v for v in source[:2])
            or type(source[2]) is not int or source[2] <= 0):
        raise ValueError('Missing source identity')
    try:
        stamp = datetime.fromisoformat(m.get('createdAt'))
    except (ValueError, TypeError):
        raise ValueError('Invalid snapshot timestamp') from None
    if stamp.tzinfo is None:
        raise ValueError('Snapshot timestamp must be timezone-aware')
    numbers = {}
    schemas = {}
    for item in m['tables']:
        name, columns, *_ = _segment_identity(item)
        count = numbers.get(name, 0)
        if (type(item.get('segment')) is not int or item['segment'] != count
                or (name in schemas and schemas[name] != columns)):
            raise ValueError('Invalid table segment inventory')
        numbers[name] = count + 1
        schemas[name] = columns
    # Missing from the selection is different from absent in the database.
    # Older manifests without inventories can still reuse the same present tables.
    absent = m.get('absentTables', [])
    excluded = m.get('excludedTables', [])
    for inventory in (absent, excluded):
        if (not isinstance(inventory, list)
                or any(not isinstance(name, str) or not name for name in inventory)
                or len(set(inventory)) != len(inventory)):
            raise ValueError('Invalid table coverage')
    present = set(schemas)
    if present.intersection(absent) or (present | set(absent)).intersection(excluded):
        raise ValueError('Conflicting table coverage')
    return (*source, frozenset(present.union(absent))), stamp


def assemble_delta(staging, destination, expected_manifest_sha256, *,
                   previous_archive, expected_previous_sha256):
    """Rebuild a FULL ZIP from a trusted current manifest, base and changed parts.

    Missing staging members are reusable only when the authenticated matching
    COPY bytes, table and schema are present in the verified earlier ZIP. The
    current manifest must be independently established as a complete snapshot:
    neither time watermarks nor this helper certify source change capture.
    No network, SQL, source mutation, automatic retirement or restore claim.
    """
    staging = Path(staging)
    raw, current = _staged_manifest(staging, expected_manifest_sha256)
    current_source, current_time = _snapshot_identity(current)
    allowed = {item['file'] for item in current['tables']} | {'manifest.json'}
    if any(path.name not in allowed for path in staging.iterdir()):
        raise ValueError('Unexpected delta member')
    if not _hex(expected_previous_sha256):
        raise ValueError('Invalid base archive digest')
    with _open_regular(previous_archive) as stream:
        if not 0 < os.fstat(stream.fileno()).st_size <= MAX_BYTES:
            raise ValueError('Base archive size limit')
        def verify_base():
            stream.seek(0)
            if hashlib.file_digest(stream, 'sha256').hexdigest() != expected_previous_sha256:
                raise ValueError('Base archive digest mismatch')
            stream.seek(0)
        verify_base()
        with zipfile.ZipFile(stream) as base:
            names = base.namelist()
            if (len(names) != len(set(names))
                    or base.getinfo('manifest.json').file_size > MAX_MANIFEST):
                raise ValueError('Invalid base archive directory')
            old_raw = base.read('manifest.json')
            old = _manifest(old_raw, hashlib.sha256(old_raw).hexdigest())
            source, old_time = _snapshot_identity(old)
            if (source != current_source or old_time > current_time
                    or (old_time == current_time and old_raw != raw)):
                raise ValueError('Incompatible source snapshot')
            if names != [item['file'] for item in old['tables']] + ['manifest.json']:
                raise ValueError('Base archive inventory mismatch')
            matching = {}
            for item in old['tables']:
                if base.getinfo(item['file']).file_size != item['bytes']:
                    raise ValueError('Base segment size mismatch')
                matching[_segment_identity(item)] = item['file']
            reused = transferred = 0

            def open_segment(item):
                nonlocal reused, transferred
                path = staging / item['file']
                if path.exists() or path.is_symlink():
                    transferred += item['bytes']
                    return _open_regular(path)
                member = matching.get(_segment_identity(item))
                if member is None:
                    raise ValueError('Missing changed segment')
                reused += 1
                return base.open(member)
            receipt = _assemble_checked(raw, current, destination, open_segment,
                                        before_publish=verify_base)
        return dict(receipt, reusedSegments=reused, deltaSegmentBytes=transferred,
                    previousArchiveSha256=expected_previous_sha256,
                    sourceCopyAvoidedBytes=None, completeSourceProof=False)

def _checked_file(stream, expected):
    if not _hex(expected) or not 0 < os.fstat(stream.fileno()).st_size <= MAX_BYTES:
        raise ValueError('Invalid archive identity or size')
    stream.seek(0)
    if hashlib.file_digest(stream, 'sha256').hexdigest() != expected:
        raise ValueError('Archive digest mismatch')
    stream.seek(0)


def _zip_manifest(archive):
    names = archive.namelist()
    if (len(names) != len(set(names)) or 'manifest.json' not in names
            or archive.getinfo('manifest.json').file_size > MAX_MANIFEST):
        raise ValueError('Invalid archive directory')
    raw = archive.read('manifest.json')
    m = _manifest(raw, hashlib.sha256(raw).hexdigest())
    source = _snapshot_identity(m)
    if names != [item['file'] for item in m['tables']] + ['manifest.json']:
        raise ValueError('Archive inventory mismatch')
    for item in m['tables']:
        if archive.getinfo(item['file']).file_size != item['bytes']:
            raise ValueError('Archive segment size mismatch')
    return raw, m, source


DELTA_VERSION = 'bob-evidence-delta-v1'
MAX_DELTA_RECEIPT = 1024


def prepare_delta_package(previous_archive, current_archive, destination, *,
                          expected_previous_sha256, expected_current_sha256):
    """Offline compressed package from two authenticated, complete snapshots.

    Store only changed segments plus the complete current manifest. Do not
    substitute this for a source change ledger or independent database restore.
    The resulting plaintext ZIP is private scratch for existing encryption.
    """
    destination = Path(destination)
    if destination.exists() or destination.is_symlink():
        raise FileExistsError(destination)
    with _open_regular(previous_archive) as previous, _open_regular(current_archive) as current:
        _checked_file(previous, expected_previous_sha256)
        _checked_file(current, expected_current_sha256)
        full_size = os.fstat(current.fileno()).st_size
        with tempfile.TemporaryDirectory(dir=destination.parent) as tmp:
            candidate = Path(tmp) / 'delta.zip'
            with zipfile.ZipFile(previous) as base, zipfile.ZipFile(current) as target:
                _, old, (before_source, before_time) = _zip_manifest(base)
                raw, new, (after_source, after_time) = _zip_manifest(target)
                if before_source != after_source or before_time >= after_time:
                    raise ValueError('Incompatible source snapshot')
                matching = {_segment_identity(item): item['file'] for item in old['tables']}
                manifest_hash = hashlib.sha256(raw).hexdigest()
                meta = dict(version=DELTA_VERSION, baseSha256=expected_previous_sha256,
                            manifestSha256=manifest_hash)
                changed = []
                reused_bytes = 0
                with zipfile.ZipFile(candidate, 'w', zipfile.ZIP_DEFLATED, compresslevel=6) as out:
                    for item in new['tables']:
                        member = matching.get(_segment_identity(item))
                        with target.open(item['file']) as src:
                            if member is None:
                                with out.open(item['file'], 'w') as dst:
                                    _copy_checked(src, dst, item)
                                changed.append(item)
                            else:
                                _copy_checked(src, None, item)
                                with base.open(member) as old_src:
                                    _copy_checked(old_src, None, item)
                                reused_bytes += item['bytes']
                        if candidate.stat().st_size > MAX_BYTES:
                            raise ValueError('Compressed byte limit')
                    out.writestr('manifest.json', raw)
                    out.writestr('delta.json', json.dumps(meta, sort_keys=True, separators=(',', ':')))
            _checked_file(previous, expected_previous_sha256)
            _checked_file(current, expected_current_sha256)
            size = candidate.stat().st_size
            if size > MAX_BYTES:
                raise ValueError('Compressed byte limit')
            with zipfile.ZipFile(candidate) as out:
                if (out.namelist() != [i['file'] for i in changed] + ['manifest.json', 'delta.json']
                        or out.read('manifest.json') != raw
                        or json.loads(out.read('delta.json')) != meta):
                    raise ValueError('Delta package inventory mismatch')
                for item in changed:
                    with out.open(item['file']) as src:
                        _copy_checked(src, None, item)
            result = dict(fullArchiveBytes=full_size, deltaArchiveBytes=size,
                          reusedSegmentBytes=reused_bytes, changedSegments=len(changed),
                          changedSegmentBytes=sum(i['bytes'] for i in changed),
                          manifestSha256=manifest_hash, baseSha256=expected_previous_sha256,
                          completeSourceProof=False, sourceCopyAvoidedBytes=None,
                          byteVerification=True, restoreVerified=False, evidenceDeleted=False,
                          deletionPermitted=False)
            if size >= full_size:
                return dict(result, status='not-smaller', candidatePublished=False)
            os.chmod(candidate, 0o600)
            with candidate.open('rb') as src:
                digest = hashlib.file_digest(src, 'sha256').hexdigest()
            _publish(candidate, destination)
            return dict(result, status='candidate', candidatePublished=True, sha256=digest,
                        savedBytes=full_size-size)


def restore_delta_package(package, destination, *, expected_package_sha256,
                          expected_manifest_sha256, previous_archive,
                          expected_previous_sha256):
    """Read an authenticated delta package and reconstruct its full ZIP offline."""
    destination = Path(destination)
    if destination.exists() or destination.is_symlink():
        raise FileExistsError(destination)
    with _open_regular(package) as stream:
        _checked_file(stream, expected_package_sha256)
        with tempfile.TemporaryDirectory(dir=destination.parent) as tmp:
            stage = Path(tmp)
            with zipfile.ZipFile(stream) as z:
                names = z.namelist()
                if (len(names) != len(set(names)) or 'manifest.json' not in names
                        or 'delta.json' not in names
                        or z.getinfo('manifest.json').file_size > MAX_MANIFEST
                        or z.getinfo('delta.json').file_size > MAX_DELTA_RECEIPT):
                    raise ValueError('Invalid delta directory')
                raw = z.read('manifest.json')
                m = _manifest(raw, expected_manifest_sha256)
                _snapshot_identity(m)
                if json.loads(z.read('delta.json')) != dict(
                        version=DELTA_VERSION, baseSha256=expected_previous_sha256,
                        manifestSha256=expected_manifest_sha256):
                    raise ValueError('Delta binding mismatch')
                items = {item['file']: item for item in m['tables']}
                if any(n not in items and n not in ('manifest.json', 'delta.json') for n in names):
                    raise ValueError('Unexpected delta member')
                (stage / 'manifest.json').write_bytes(raw)
                for name in names:
                    item = items.get(name)
                    if item is None:
                        continue
                    if z.getinfo(name).file_size != item['bytes']:
                        raise ValueError('Delta segment size mismatch')
                    with z.open(name) as src, (stage / name).open('xb') as out:
                        _copy_checked(src, out, item)
            _checked_file(stream, expected_package_sha256)
            return assemble_delta(stage, destination, expected_manifest_sha256,
                                  previous_archive=previous_archive,
                                  expected_previous_sha256=expected_previous_sha256)


def recompress(source, destination, expected_archive_sha256):
    """Offline candidate only: reuse a trusted ZIP, never export or replace it.

    Preserve exact manifest and logical COPY bytes; a new container hash is
    NOT a database restore proof or authority to retire the original.
    """
    source, destination = Path(source), Path(destination)
    if destination.exists() or destination.is_symlink():
        raise FileExistsError(destination)
    if not _hex(expected_archive_sha256):
        raise ValueError('Invalid archive digest')
    with _open_regular(source) as original:
        source_size = os.fstat(original.fileno()).st_size
        if not 0 < source_size <= MAX_BYTES:
            raise ValueError('Source archive size limit')
        if hashlib.file_digest(original, 'sha256').hexdigest() != expected_archive_sha256:
            raise ValueError('Source archive digest mismatch')
        original.seek(0)
        with tempfile.TemporaryDirectory(dir=destination.parent) as tmp:
            candidate = Path(tmp) / 'candidate.zip'
            with zipfile.ZipFile(original) as src:
                names = src.namelist()
                if len(names) != len(set(names)):
                    raise ValueError('Duplicate archive members')
                if src.getinfo('manifest.json').file_size > MAX_MANIFEST:
                    raise ValueError('Manifest too large')
                raw = src.read('manifest.json')
                m = _manifest(raw, hashlib.sha256(raw).hexdigest())
                expected = [x['file'] for x in m['tables']] + ['manifest.json']
                if names != expected:
                    raise ValueError('Unexpected archive members')
                with zipfile.ZipFile(candidate, 'w', zipfile.ZIP_DEFLATED,
                                     compresslevel=6) as out:
                    for item in m['tables']:
                        if src.getinfo(item['file']).file_size != item['bytes']:
                            raise ValueError('Segment size mismatch')
                        with src.open(item['file']) as inp, out.open(item['file'], 'w') as dest:
                            _copy_checked(inp, dest, item)
                        if candidate.stat().st_size > MAX_BYTES:
                            raise ValueError('Compressed byte limit')
                    out.writestr('manifest.json', raw)
            original.seek(0)
            if hashlib.file_digest(original, 'sha256').hexdigest() != expected_archive_sha256:
                raise ValueError('Source changed during recompression')
            size = candidate.stat().st_size
            if size > MAX_BYTES:
                raise ValueError('Compressed byte limit')
            with zipfile.ZipFile(candidate) as out:
                if out.namelist() != expected or out.read('manifest.json') != raw:
                    raise ValueError('Candidate inventory mismatch')
                for item in m['tables']:
                    with out.open(item['file']) as inp:
                        _copy_checked(inp, None, item)
            receipt = dict(originalArchiveBytes=source_size, archiveBytes=size,
                           sourceBytes=sum(x['bytes'] for x in m['tables']),
                           segments=len(m['tables']), byteVerification=True,
                           restoreVerified=False, evidenceDeleted=False,
                           deletionPermitted=False, originalSha256=expected_archive_sha256)
            if size >= source_size:
                return dict(receipt, status='not-smaller', candidatePublished=False)
            os.chmod(candidate, 0o600)
            with candidate.open('rb') as stream:
                digest = hashlib.file_digest(stream, 'sha256').hexdigest()
            _publish(candidate, destination)
            return dict(receipt, status='candidate', candidatePublished=True,
                        sha256=digest, savedBytes=source_size-size)
