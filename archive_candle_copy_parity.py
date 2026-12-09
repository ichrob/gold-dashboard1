"""Cross-check a saved PostgreSQL candle COPY table against the verified R2 snapshot.

Offline only. The independent source receipt must identify the exact same closed
source snapshot (not a later D1 current-window or a receipt made from the ZIP).
No network, production reads, source change capture, deletion or cutover.
"""
import hashlib
import json
from datetime import datetime, timezone
from decimal import Decimal
from pathlib import Path
import shutil
import sqlite3
import tempfile
import zipfile

import evidence_archive
import external_archive_assembler as assembly
from cloudflare_candle_delta import canonical
from cloudflare_candle_history_receipt import normalized_page
from cloudflare_candle_snapshot_receipt import SnapshotReceipt, verify_snapshot

TABLE = 'bob_candle_evidence'
COLUMNS = [['source_key', 'text'], ['open_time', 'bigint'], ['fingerprint', 'text'],
           ['payload', 'jsonb'], ['recorded_at', 'timestamp with time zone']]
ESCAPES = {ord('b'): 8, ord('f'): 12, ord('n'): 10, ord('r'): 13,
           ord('t'): 9, ord('v'): 11, 92: 92}


def copy_field(raw):
    """Decode only standard COPY TO text escapes; invalid/null values fail closed."""
    if raw == b'\\N':
        raise ValueError('Unexpected NULL candle field')
    out = bytearray()
    i = 0
    while i < len(raw):
        value = raw[i]
        i += 1
        if value != 92:
            out.append(value)
            continue
        if i == len(raw) or raw[i] not in ESCAPES:
            raise ValueError('Unexpected COPY text escape')
        out.append(ESCAPES[raw[i]])
        i += 1
    return out.decode('utf-8')


def receipt_float(literal):
    """Only compare a COPY decimal if the receipt can express its exact value."""
    value = float(literal)
    original = Decimal(literal)
    if not original.is_finite() or Decimal(str(value)) != original:
        raise ValueError('Candle decimal loses precision in the archive receipt')
    return value


def copy_row(line, *, now):
    if not line.endswith(b'\n') or len(line) > evidence_archive.MAX_ROW_BYTES + 1:
        raise ValueError('Invalid candle COPY row')
    cols = line[:-1].split(b'\t')
    if len(cols) != len(COLUMNS):
        raise ValueError('Unexpected candle COPY columns')
    key, clock, fingerprint, payload, stamp = map(copy_field, cols)
    at = datetime.fromisoformat(stamp)
    if at.tzinfo is None:
        raise ValueError('Candle timestamp has no UTC offset')
    row = dict(source_key=key, open_time=int(clock), fingerprint=fingerprint,
               payload=json.loads(payload, parse_float=receipt_float),
               recorded_at=at.astimezone(timezone.utc).strftime('%Y-%m-%dT%H:%M:%S.%fZ'))
    return normalized_page([row], now=now)[0]


def verify_candle_copy(zip_path, expected_zip_sha256, expected_source, r2_pages, *, now):
    """Return equality of saved COPY values and complete independent source receipt.

    Matching exact identities/payload values/timestamps is not a PostgreSQL
    recovery replay or a writer-drain proof. Neither archive is modified.
    """
    zip_path = Path(zip_path)
    with assembly._open_regular(zip_path) as stream:
        assembly._checked_file(stream, expected_zip_sha256)
        with zipfile.ZipFile(stream) as archive:
            _, manifest, identity = assembly._zip_manifest(archive)
            if identity[0][:2] != ('bob_push_db', 'public'):
                raise ValueError('Unexpected source schema')
            parts = [item for item in manifest['tables'] if item['name'] == TABLE]
            if not parts or any(item['columns'] != COLUMNS for item in parts):
                raise ValueError('Missing or changed candle source schema')
            raw_bytes = sum(item['bytes'] for item in parts)
            if shutil.disk_usage(zip_path.parent).free < 3 * raw_bytes + 32 * 1024 * 1024:
                raise ValueError('Insufficient private scratch for candle comparison')
            # The R2 pages are independently checked before interpreting the ZIP.
            verify_snapshot(expected_source, r2_pages, now=now)
            with tempfile.TemporaryDirectory(prefix='bob-candle-parity-', dir=zip_path.parent) as tmp:
                db = sqlite3.connect(Path(tmp) / 'rows.sqlite')
                try:
                    db.execute('PRAGMA temp_store=FILE')
                    db.execute('PRAGMA cache_size=-2048')
                    db.execute('CREATE TABLE rows(k TEXT, t INTEGER, f TEXT, row TEXT, PRIMARY KEY(k,t,f)) WITHOUT ROWID')
                    for item in parts:
                        h = hashlib.sha256()
                        count = size = 0
                        with archive.open(item['file']) as src:
                            while line := src.readline(evidence_archive.MAX_ROW_BYTES + 2):
                                size += len(line)
                                count += 1
                                if size > item['bytes'] or count > item['rows']:
                                    raise ValueError('Candle segment exceeds manifest')
                                h.update(line)
                                row = copy_row(line, now=now)
                                try:
                                    db.execute('INSERT INTO rows VALUES(?,?,?,?)',
                                        (row['source_key'], row['open_time'], row['fingerprint'], canonical(row)))
                                except sqlite3.IntegrityError:
                                    raise ValueError('Duplicate candle original identity') from None
                        if (size, count, h.hexdigest()) != (item['bytes'], item['rows'], item['sha256']):
                            raise ValueError('Candle COPY segment mismatch')
                    actual = SnapshotReceipt(expected_source['snapshotId'], now=now)
                    cursor = db.execute('SELECT row FROM rows ORDER BY k,t,f')
                    while page := cursor.fetchmany(500):
                        actual.add([json.loads(row[0]) for row in page])
                    if canonical(actual.result()) != canonical(expected_source):
                        raise ValueError('Candle COPY is not the independent R2 source snapshot')
                finally:
                    db.close()
        assembly._checked_file(stream, expected_zip_sha256)
    return dict(copyValuesMatch=True, rows=actual.count, sourceSnapshotSha256=actual.result()['sha256'],
                archiveSha256=expected_zip_sha256, candleCopyBytes=raw_bytes,
                sourceDrainVerified=False, sourceCopyAvoidedBytes=None,
                restoreVerified=False, evidenceDeleted=False, deletionPermitted=False)
