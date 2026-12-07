"""Record the candle contents of the regular, independently restored backup."""
from contextlib import ExitStack
from decimal import Decimal
import hashlib
import heapq
import zipfile

from candle_reliability import KEYS
from cloudflare_candle_backup_stage import COLUMNS, MAX_LINE, TABLE, decoded_copy_row
from cloudflare_candle_history_receipt import HEX64
from cloudflare_candle_delta import canonical


def _exact_float(literal):
    value = float(literal)
    if Decimal(str(value)) != Decimal(literal):
        raise ValueError("COPY decimal loses precision")
    return value


def _verified_lines(stream, part):
    digest = hashlib.sha256()
    size = count = 0
    while line := stream.readline(MAX_LINE + 1):
        if len(line) > MAX_LINE or not line.endswith(b'\n'):
            raise ValueError("Invalid candle COPY line")
        digest.update(line)
        count += 1
        size += len(line)
        yield line
    if (size, count, digest.hexdigest()) != (part['bytes'], part['rows'], part['sha256']):
        raise ValueError("Candle segment differs from restored export")


def from_restored_backup(downloaded, export, receipt):
    if (receipt.get('restoreVerified') is not True or receipt.get('remoteDownloadVerified') is not True
            or receipt.get('encryptionVerified') is not True or not export.get('sha256')
            or receipt.get('archiveSha256') != export['sha256'] or export.get('sourceSchema') != 'public'
            or receipt.get('studyArchiveSnapshotAt') != export['createdAt']):
        raise ValueError("Unbound restored candle backup")
    columns = list(COLUMNS)
    parts = [p for p in export['tables'] if p['name'] == TABLE]
    if (not 0 < len(parts) <= 32 or [p['segment'] for p in parts] != list(range(len(parts)))
            or len({p['file'] for p in parts}) != len(parts)
            or any(list(map(tuple,p['columns'])) != list(COLUMNS.items()) for p in parts)):
        raise ValueError("Invalid candle segment inventory")
    expected = receipt['restoredResearchRows'][TABLE]
    if type(expected) is not int or expected != sum(p['rows'] for p in parts):
        raise ValueError("Restored count differs from source inventory")
    total = hashlib.sha256()
    hashes, counts = {}, {}
    previous = None
    # The existing exporter already byte-sorts COPY lines in each segment.
    # Keep one bounded row per segment; no additional SQL or sorting files.
    with zipfile.ZipFile(downloaded) as archive, ExitStack() as opened:
        streams = [_verified_lines(opened.enter_context(archive.open(p['file'])), p) for p in parts]
        for line in heapq.merge(*streams):
            row, _ = decoded_copy_row(line, columns, parse_float=_exact_float)
            key = row['source_key']
            if key not in KEYS or row['open_time'] <= 0 or not HEX64.fullmatch(row['fingerprint']):
                raise ValueError("Unknown candle identity")
            # PostgreSQL COPY sorts the decimal clock spelling lexically.
            # Use exactly this ordering for reproduction from an external archive.
            identity = key, str(row['open_time']), row['fingerprint']
            if previous is not None and identity <= previous:
                raise ValueError("Duplicate or unordered candle identity")
            previous = identity
            if key not in hashes:
                hashes[key] = hashlib.sha256()
                counts[key] = 0
            record = canonical(row).encode('ascii') + b'\n'
            total.update(record)
            hashes[key].update(record)
            counts[key] += 1
    if sum(counts.values()) != expected:
        raise ValueError("Incomplete restored candle inventory")
    return dict(version=1, status='verified', order='source-key/decimal-clock-text/fingerprint',
                encoding='canonical-json-ascii-lines-v1', count=expected, sha256=total.hexdigest(),
                series={k:dict(count=counts[k],sha256=h.hexdigest()) for k,h in hashes.items()},
                archiveSha256=export['sha256'], exportStartedAt=export['createdAt'])
