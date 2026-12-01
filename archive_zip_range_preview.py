"""Bounded local ZIP-byte reconstruction preview. No remote operations or deletion."""
import gzip
import hashlib
from pathlib import Path
import shutil
import struct
import tempfile
import zipfile

MAX_SIZE = 512 * 1024**2
MAX_MEMBERS = 4096
BLOCK = 1024**2
HEADER = struct.Struct('>8sQQ32s32s')
COMMAND = struct.Struct('>BQQ')
MAGIC = b'BOBZPR01'


def digest(path):
    with open(path, 'rb') as stream:
        return hashlib.file_digest(stream, 'sha256').digest()


def exact(stream, n):
    data = stream.read(n)
    if len(data) != n:
        raise ValueError('Truncated range')
    return data


def transfer(source, target, count):
    while count:
        block = exact(source, min(count, BLOCK))
        target.write(block)
        count -= len(block)


def ranges(path):
    """Only compressed member payloads, not headers or central directory."""
    with zipfile.ZipFile(path) as z, open(path, 'rb') as f:
        members = sorted(z.infolist(), key=lambda x: x.header_offset)
        if len(members) > MAX_MEMBERS:
            raise ValueError('Too many members')
        end = 0
        for i, m in enumerate(members):
            if m.header_offset < end or m.flag_bits & 1:
                raise ValueError('Overlapping or encrypted ZIP member')
            f.seek(m.header_offset)
            header = exact(f, 30)
            if header[:4] != b'PK\x03\x04':
                raise ValueError('Invalid local header')
            name_len, extra_len = struct.unpack_from('<HH', header, 26)
            start = m.header_offset + 30 + name_len + extra_len
            end = start + m.compress_size
            boundary = members[i+1].header_offset if i+1 < len(members) else z.start_dir
            if end > boundary or end > path.stat().st_size:
                raise ValueError('Invalid compressed range')
            if not m.compress_size:
                continue
            f.seek(start)
            h = hashlib.sha256()
            left = m.compress_size
            while left:
                block = exact(f, min(left, BLOCK))
                h.update(block)
                left -= len(block)
            yield start, m.compress_size, h.digest()


def restore(recipe, base, destination, old_sha, new_sha):
    """Validate bounds and hashes, and publish only a verified reconstruction."""
    base, destination = Path(base), Path(destination)
    if destination.exists() or digest(base) != bytes.fromhex(new_sha):
        raise ValueError('Wrong base or destination exists')
    with tempfile.TemporaryDirectory(dir=destination.parent) as tmp:
        output = Path(tmp) / 'restore.zip'
        with gzip.open(recipe, 'rb') as r, base.open('rb') as b, output.open('xb') as out:
            magic, old_size, base_size, oh, bh = HEADER.unpack(exact(r, HEADER.size))
            if (magic != MAGIC or not 0 < old_size <= MAX_SIZE or
                    not 0 < base_size <= MAX_SIZE or base_size != base.stat().st_size or
                    oh != bytes.fromhex(old_sha) or bh != bytes.fromhex(new_sha)):
                raise ValueError('Invalid recipe identity')
            written = commands = 0
            while written < old_size:
                kind, offset, length = COMMAND.unpack(exact(r, COMMAND.size))
                commands += 1
                if commands > 2*MAX_MEMBERS+1 or not 0 < length <= old_size-written:
                    raise ValueError('Invalid command length')
                if kind == 1 and offset + length <= base_size:
                    b.seek(offset)
                    transfer(b, out, length)
                elif kind == 0 and offset == 0:
                    transfer(r, out, length)
                else:
                    raise ValueError('Invalid command range')
                written += length
            if r.read(1):
                raise ValueError('Trailing recipe data')
        if digest(output) != oh or digest(base) != bh:
            raise ValueError('Reconstruction hash mismatch')
        # Link fails if a destination was created concurrently.
        import os
        os.link(output, destination)


def preview(old, base, old_sha, new_sha, scratch):
    old, base, scratch = Path(old), Path(base), Path(scratch)
    sizes = old.stat().st_size, base.stat().st_size
    if old.samefile(base) or not all(0 < n <= MAX_SIZE for n in sizes):
        raise ValueError('Invalid input archives')
    oh, bh = bytes.fromhex(old_sha), bytes.fromhex(new_sha)
    if len(oh) != 32 or len(bh) != 32 or digest(old) != oh or digest(base) != bh:
        raise ValueError('Independent receipt hash mismatch')
    if shutil.disk_usage(scratch).free < 2*sizes[0] + 64*1024**2:
        raise ValueError('Insufficient scratch space')
    lookup = {(n, h): start for start, n, h in ranges(base)}
    with tempfile.TemporaryDirectory(dir=scratch) as tmp:
        recipe, output = Path(tmp)/'recipe.gz', Path(tmp)/'restore.zip'
        copied = matches = cursor = 0
        with gzip.open(recipe, 'wb', compresslevel=6) as r, old.open('rb') as source:
            r.write(HEADER.pack(MAGIC, *sizes, oh, bh))
            def literal(start, n):
                if n:
                    r.write(COMMAND.pack(0, 0, n))
                    source.seek(start)
                    transfer(source, r, n)
            for start, n, h in ranges(old):
                offset = lookup.get((n, h))
                if offset is None:
                    continue
                literal(cursor, start-cursor)
                r.write(COMMAND.pack(1, offset, n))
                copied += n
                matches += 1
                cursor = start+n
            literal(cursor, sizes[0]-cursor)
        restore(recipe, base, output, old_sha, new_sha)
        if digest(old) != oh:
            raise ValueError('Original changed during preview')
        packed = recipe.stat().st_size
        return dict(status='candidate' if packed+36 < sizes[0] else 'no-storage-gain',
                    matchedMembers=matches, copiedBytes=copied, originalBytes=sizes[0],
                    recipeBytes=packed, estimatedEncryptedRecipeBytes=packed+36,
                    estimatedNetBytes=max(0, sizes[0]-packed-36),
                    localReconstructionVerified=True, remoteRestoreVerified=False,
                    deletionPermitted=False, physicalBytesFreed=0)
