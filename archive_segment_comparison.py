"""Measure matching COPY segments in two receipt-bound, locally decrypted ZIPs."""
import argparse
from collections import Counter
import hashlib
import json
import os
import re
import zipfile
import zlib

from evidence_archive import MAX_BYTES, MAX_RAW_BYTES, SEGMENT_BYTES, VERSION

MANIFEST_LIMIT = 2 * 1024 * 1024


def inspect(source, expected, benchmark):
    if not re.fullmatch('[0-9a-f]{64}', expected):
        raise ValueError('A verified archive SHA-256 is required')
    # Hash and inspect the same open file. Never extract records to disk.
    with open(source, 'rb') as handle:
        if os.fstat(handle.fileno()).st_size > MAX_BYTES:
            raise ValueError('Archive exceeds size budget')
        if hashlib.file_digest(handle, 'sha256').hexdigest() != expected:
            raise ValueError('Archive differs from its receipt')
        handle.seek(0)
        with zipfile.ZipFile(handle) as archive:
            members = archive.infolist()
            if (len(members) != len(set(archive.namelist())) or
                    archive.getinfo('manifest.json').file_size > MANIFEST_LIMIT or
                    sum(m.file_size for m in members) > MAX_RAW_BYTES + MANIFEST_LIMIT):
                raise ValueError('Invalid archive inventory')
            manifest = json.loads(archive.read('manifest.json'))
            tables = manifest['tables']
            if (manifest['version'] != VERSION or not tables or
                    len(members) != len(tables) + 1):
                raise ValueError('Unsupported archive inventory')
            scope = tuple(manifest[k] for k in ('scope','sourceDatabase','sourceSchema','postgresVersion'))
            segments = []
            totals = {1: 0, 3: 0}
            for index, item in enumerate(tables):
                info = archive.getinfo(f'{index}.copy')
                if (info.filename != item['file'] or info.file_size != item['bytes'] or
                        info.file_size > SEGMENT_BYTES):
                    raise ValueError('Invalid COPY segment')
                digest = hashlib.sha256()
                rows = 0
                compressors = {level: zlib.compressobj(level, wbits=-15) for level in totals} if benchmark else {}
                with archive.open(info) as stream:
                    for block in iter(lambda: stream.read(1024*1024), b''):
                        digest.update(block)
                        rows += block.count(b'\n')
                        for level, codec in compressors.items():
                            totals[level] += len(codec.compress(block))
                for level, codec in compressors.items():
                    totals[level] += len(codec.flush())
                if digest.hexdigest() != item['sha256'] or rows != item['rows']:
                    raise ValueError('COPY segment differs from manifest')
                key = (item['name'], json.dumps(item['columns']), rows, info.file_size, item['sha256'])
                segments.append((key, info.compress_size))
    return scope, segments, totals


def compare(previous, previous_sha, current, current_sha, benchmark=False):
    if previous_sha == current_sha:
        raise ValueError('Two distinct archived snapshots are required')
    previous_scope, old, _ = inspect(previous, previous_sha, False)
    current_scope, new, totals = inspect(current, current_sha, benchmark)
    if previous_scope != current_scope:
        raise ValueError('Source scopes differ')
    available = Counter(key for key, _ in old)
    matches = matched_bytes = 0
    for key, compressed in new:
        if available[key] > 0:
            available[key] -= 1
            matches += 1
            matched_bytes += compressed
    result = dict(currentSegments=len(new), matchedSegments=matches,
                  currentCompressedPayloadBytes=sum(size for _, size in new),
                  matchedCompressedPayloadBytes=matched_bytes)
    if benchmark:
        result['deflatePayloadBytes'] = totals
    return result


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ('previous', 'previous_sha', 'current', 'current_sha'):
        parser.add_argument(name)
    parser.add_argument('--benchmark', action='store_true',
                        help='Measure raw DEFLATE payload bytes for levels 1 and 3 on current data')
    print(json.dumps(compare(**vars(parser.parse_args())), sort_keys=True))
