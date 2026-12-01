"""Publish and independently restore a bounded, consistent candle snapshot in private R2."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import tempfile
import time
from urllib.request import Request, build_opener

from bob_auth import NoRedirect
from candle_reliability import KEYS
from cloudflare_candle_delta import canonical
from cloudflare_candle_history_bundle import MAX_PAGE_BYTES, pack
from cloudflare_candle_history_receipt import PAGE_LIMIT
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


def publish(key):
    import psycopg
    now = time.time()
    with tempfile.TemporaryDirectory(prefix='bob-candle-snapshot-') as tmp:
        root = Path(tmp)
        with psycopg.connect(os.environ['DATABASE_URL'], connect_timeout=5,
                             options='-c default_transaction_read_only=on -c statement_timeout=5000') as conn:
            conn.execute('SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY')
            manifest = stage(conn, key, root, now)
        for page in manifest['pages']:
            digest = page['compressedSha256']
            exchange('pages', digest, (root / digest).read_bytes())
        verified = restore_snapshot(manifest, now)
        data = canonical(manifest).encode('ascii')
        digest = hashlib.sha256(data).hexdigest()
        exchange('snapshots', digest, data)
        if exchange('snapshots', digest) != data:
            raise ValueError('Published manifest differs')
    return {'key': key, 'rows': verified['count'], 'sourceDigest': verified['sha256'],
            'manifest': digest, 'pages': len(manifest['pages']),
            'compressedBytes': sum(p['compressedBytes'] for p in manifest['pages'])}


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('key', choices=sorted(KEYS))
    print(json.dumps(publish(parser.parse_args().key)))
