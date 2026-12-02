"""Publish and independently restore a bounded, consistent candle snapshot in private R2."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import tempfile
import time
from urllib.error import HTTPError
from urllib.request import Request, build_opener

from bob_auth import NoRedirect
from candle_reliability import KEYS, FRAMES
from cloudflare_candle_delta import canonical
from cloudflare_candle_history_bundle import MAX_PAGE_BYTES, pack, restore
from cloudflare_candle_history_receipt import HEX64, PAGE_LIMIT, normalized_page
from cloudflare_candle_snapshot_receipt import SnapshotReceipt, verify_snapshot

BASE = 'https://bob-source-state.robsimon.workers.dev/v1/candle-archive/'
MAX_ROWS = 200000
MAX_TOTAL_BYTES = 64 * 1024 * 1024


def exchange(kind, digest, body=None):
    token = os.environ['BOB_SOURCE_D1_TOKEN']
    req = Request(BASE + kind + '/' + digest, data=body,
                  method='GET' if body is None else 'PUT',
                  headers={'Authorization': 'Bearer ' + token,
                           'Content-Type': 'application/octet-stream',
                           'User-Agent': 'Bob-Private-Candle-History/1'})
    with build_opener(NoRedirect()).open(req, timeout=15) as response:
        data = response.read(MAX_PAGE_BYTES + 1)
    if body is None and (len(data) > MAX_PAGE_BYTES or hashlib.sha256(data).hexdigest() != digest):
        raise ValueError('Archive object checksum mismatch')
    return data


def stage(conn, key, directory, now):
    if key not in KEYS:
        raise ValueError('Invalid candle series')
    snapshot = conn.execute("SELECT pg_current_snapshot()::text").fetchone()[0]
    count = 0
    after = (0, '')
    while True:
        identities = conn.execute("""SELECT open_time,fingerprint FROM bob_candle_evidence
            WHERE source_key=%s AND (open_time,fingerprint)>(%s,%s)
            ORDER BY open_time,fingerprint LIMIT %s""", (key, *after, PAGE_LIMIT)).fetchall()
        if not identities:
            break
        count += len(identities)
        if count > MAX_ROWS:
            raise ValueError('Historical snapshot outside row budget')
        after = identities[-1]
    if not count:
        raise ValueError('Historical snapshot is empty')
    source = SnapshotReceipt(key + ':' + hashlib.sha256(snapshot.encode()).hexdigest(), now=now)
    manifests = []
    size = 0
    with conn.cursor(name='bob_original_candle_history') as cur:
        cur.execute("""SELECT source_key,open_time,fingerprint,payload,
            to_char(recorded_at AT TIME ZONE 'UTC','YYYY-MM-DD"T"HH24:MI:SS.US"Z"')
            FROM bob_candle_evidence WHERE source_key=%s ORDER BY open_time,fingerprint""", (key,))
        while batch := cur.fetchmany(PAGE_LIMIT):
            rows = [dict(zip(('source_key','open_time','fingerprint','payload','recorded_at'), row))
                    for row in batch]
            manifest, data = pack(rows, now=now, after=source.last)
            source.add(rows)
            size += len(data)
            if size > MAX_TOTAL_BYTES:
                raise ValueError('Private snapshot exceeds byte budget')
            (directory / manifest['compressedSha256']).write_bytes(data)
            manifests.append(manifest)
    if source.count != count:
        raise ValueError('Source snapshot count mismatch')
    return {'version': 1, 'source': source.result(), 'key': key, 'pages': manifests}


def restore_snapshot(manifest, now):
    return verify_snapshot(manifest['source'],
        ((page, exchange('pages',page['compressedSha256'])) for page in manifest['pages']), now=now)


def publish_manifest(manifest, directory, now):
    data = canonical(manifest).encode('ascii')
    digest = hashlib.sha256(data).hexdigest()
    try:
        saved = exchange('snapshots', digest)
    except HTTPError as error:
        if error.code != 404:
            raise
        saved = None
    if saved is None:
        for page in manifest['pages']:
            page_digest = page['compressedSha256']
            exchange('pages', page_digest, (directory / page_digest).read_bytes())
    verified = restore_snapshot(manifest, now)
    if saved is None:
        exchange('snapshots', digest, data)
        saved = exchange('snapshots', digest)
    if saved != data:
        raise ValueError('Published manifest differs')
    return {'key': manifest['key'], 'rows': verified['count'], 'sourceDigest': verified['sha256'],
            'manifest': digest, 'pages': len(manifest['pages']),
            'compressedBytes': sum(p['compressedBytes'] for p in manifest['pages'])}


def publish(key):
    import psycopg
    now = time.time()
    with tempfile.TemporaryDirectory(prefix='bob-candle-snapshot-') as tmp:
        root = Path(tmp)
        with psycopg.connect(os.environ['DATABASE_URL'], connect_timeout=5,
                             options='-c default_transaction_read_only=on -c statement_timeout=5000') as conn:
            conn.execute('SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY')
            manifest = stage(conn, key, root, now)
        return publish_manifest(manifest, root, now)


def delta_archive_rows(base, key, start, end, now):
    manifest = json.loads(exchange('snapshots', base))
    if manifest['version'] != 1 or manifest['key'] != key or 'delta' in manifest:
        raise ValueError('Invalid base snapshot for delta')
    pages = [p for p in manifest['pages']
             if p['sourceReceipt']['first'][1] < end and p['sourceReceipt']['last'][1] >= start]
    if len(pages) > 4:
        raise ValueError('Archive range exceeds R2 read budget')
    out = {}
    after = None
    for page in pages:
        rows = restore(page, exchange('pages', page['compressedSha256']), now=now, after=after)
        last = rows[-1]
        after = (last['source_key'], last['open_time'], last['fingerprint'])
        for row in rows:
            if row['source_key'] != key:
                raise ValueError('Unexpected archive series')
            if start <= row['open_time'] < end:
                out[(row['open_time'], row['fingerprint'])] = canonical(row)
    return out


def stage_delta(conn, key, base, start, end, archived, directory, now):
    records = conn.execute("""SELECT source_key,open_time,fingerprint,payload,
        to_char(recorded_at AT TIME ZONE 'UTC','YYYY-MM-DD"T"HH24:MI:SS.US"Z"')
        FROM bob_candle_evidence WHERE source_key=%s AND open_time>=%s AND open_time<%s
        ORDER BY open_time,fingerprint LIMIT %s""", (key, start, end, PAGE_LIMIT + 1)).fetchall()
    rows = [dict(zip(('source_key','open_time','fingerprint','payload','recorded_at'), record))
            for record in records]
    return stage_delta_rows(key, base, start, end, rows, archived, directory, now)


def stage_delta_rows(key, base, start, end, rows, archived, directory, now):
    """Build only missing original revisions from an independently verified source.

    Shared by the legacy bounded SQL path and the external restored-backup
    path. No new SQL connection or upload is opened here.
    """
    if not valid_delta_window(key, base, start, end, now):
        raise ValueError('Invalid original delta window')
    if len(rows) > PAGE_LIMIT:
        raise ValueError('Delta range exceeds source read budget')
    records = normalized_page(rows, now=now)
    missing = archived.copy()
    delta = []
    for row in records:
        if row['source_key'] != key or not start <= row['open_time'] < end:
            raise ValueError('Original row outside delta scope')
        saved = missing.pop((row['open_time'], row['fingerprint']), None)
        if saved is None:
            delta.append(row)
        elif saved != canonical(row):
            raise ValueError('Original row differs from base archive')
    if missing:
        raise ValueError('Base archive contains rows absent in source range')
    if not delta:
        return None, len(records)
    source = SnapshotReceipt(f'delta:{key}:{base}:{start}:{end}', now=now)
    source.add(delta)
    page, data = pack(delta, now=now)
    (directory / page['compressedSha256']).write_bytes(data)
    manifest = {'version':2, 'source':source.result(), 'key':key, 'pages':[page],
                'delta':{'base':base, 'startOpenTime':start, 'endOpenTimeExclusive':end}}
    return manifest, len(records)


def valid_delta_window(key, base, start, end, now):
    if key not in KEYS or not isinstance(base, str) or not HEX64.fullmatch(base):
        return False
    step = FRAMES[key.split('/')[1]] * 60000
    return (type(start) is int and type(end) is int and start > 0
            and start % step == end % step == 0
            and 0 < end-start <= 256*step and end <= now*1000)


def stage_restored_delta(scratch, stage_result, expected_receipt, key, base, start,
                         end, archived, directory, now):
    """Use an already restored private SQLite archive, never Render PostgreSQL.

    The caller supplies the independent original source receipt. Revalidate the
    entire staged receipt before selecting a bounded source-specific window.
    This proves the backup snapshot only, not later revisions or live coverage.
    The caller still owns remote quota, immutable upload and readback gates.
    """
    from cloudflare_candle_backup_stage import source_receipt
    if not valid_delta_window(key, base, start, end, now):
        raise ValueError('Invalid original delta window')
    actual = source_receipt(scratch, stage_result, now=now)
    if canonical(actual) != canonical(expected_receipt):
        raise ValueError('Independent restored source receipt mismatch')
    rows = [json.loads(r[0]) for r in scratch.execute(
        """SELECT row_json FROM candle_stage
           WHERE source_key=? AND open_time>=? AND open_time<?
           ORDER BY open_time,fingerprint LIMIT ?""",
        (key, start, end, PAGE_LIMIT+1)).fetchall()]
    return stage_delta_rows(key, base, start, end, rows, archived, directory, now)

def publish_delta(key, base, start, end):
    import psycopg
    now = time.time()
    if (key != 'biquote/1m' or not HEX64.fullmatch(base)
            or start <= 0 or start % 60000 or end % 60000
            or not 0 < end - start <= 256 * 60000 or end > now * 1000):
        raise ValueError('Invalid BiQuote delta window')
    archived = delta_archive_rows(base, key, start, end, now)
    with tempfile.TemporaryDirectory(prefix='bob-candle-delta-') as tmp:
        root = Path(tmp)
        with psycopg.connect(os.environ['DATABASE_URL'], connect_timeout=5,
                             options='-c default_transaction_read_only=on -c statement_timeout=3000') as conn:
            manifest, count = stage_delta(conn, key, base, start, end, archived, root, now)
        published = publish_manifest(manifest, root, now) if manifest else {'key':key,'rows':0}
    return dict(published, base=base, startOpenTime=start, endOpenTimeExclusive=end,
                sourceRows=count, matchingBaseRows=len(archived))


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('key', choices=sorted(KEYS))
    parser.add_argument('--delta', nargs=3, metavar=('BASE','START_MS','END_MS'))
    args = parser.parse_args()
    if args.delta:
        base, start, end = args.delta
        result = publish_delta(args.key, base, int(start), int(end))
    else:
        result = publish(args.key)
    print(json.dumps(result))
