"""Restore an immutable native D1 observation chain to a new local SQLite file."""
import argparse
from hashlib import sha256
import json
import os
from pathlib import Path
import re
import sqlite3
import tempfile
from urllib.request import Request, build_opener

from bob_auth import NoRedirect

BASE = 'https://bob-source-state.robsimon.workers.dev/v1/candle-archive/d1-observations/'
DIGEST = re.compile('[a-f0-9]{64}')
SERIES = re.compile('(biquote|xaus)/(1m|5m|15m|30m|1h|4h)')
LIMIT = 524288
FRAMES = {'1m':1, '5m':5, '15m':15, '30m':30, '1h':60, '4h':240}
LABELS = {'biquote':'biquote · XAU/USD Broker/MT5', 'xaus':'XAUS · datierte XAU/USD-Historie'}


def fetch_object(name):
    if name != 'head' and not DIGEST.fullmatch(name):
        raise ValueError('Invalid observation archive reference')
    request = Request(BASE + name, headers={
        'Authorization': 'Bearer ' + os.environ['BOB_SOURCE_D1_TOKEN'],
        'User-Agent': 'Bob-D1-Observation-Restore/1'})
    with build_opener(NoRedirect()).open(request, timeout=15) as response:
        data = response.read(LIMIT + 1)
    if len(data) > LIMIT:
        raise ValueError('Oversized observation archive object')
    return data


def restore(output, read=fetch_object, *, pinned_tip=None):
    """Use only R2-backed reads. Publish the new file after the chain verifies."""
    output = Path(output)
    if output.exists():
        raise FileExistsError(output)
    if pinned_tip is None:
        head = json.loads(read('head'))
        tip, start, expected = head['tip'], head['start'], head['after']
        if head.get('version') != 1 or type(start) is not int or start <= 0:
            raise ValueError('Invalid observation archive head')
    else:
        # The pinned immutable tip is sufficient, even after the head advances
        # or the mutable pointer becomes unavailable.
        tip, start, expected = pinned_tip, None, None
    if not isinstance(tip, str) or not DIGEST.fullmatch(tip):
        raise ValueError('Invalid observation archive tip')
    cursor, count, pages = tip, 0, 0
    with tempfile.TemporaryDirectory(dir=output.parent) as directory:
        staged = Path(directory, 'observations.sqlite')
        conn = sqlite3.connect(staged)
        try:
            conn.execute('''CREATE TABLE observations(source_key TEXT,open_time INTEGER,
                digest TEXT,payload TEXT,d1_first_seen_ms INTEGER,
                PRIMARY KEY(source_key,open_time,digest)) WITHOUT ROWID''')
            conn.execute('CREATE TABLE receipt(tip TEXT PRIMARY KEY,start_ms INTEGER,rows INTEGER,pages INTEGER)')
            while cursor is not None:
                data = read(cursor)
                if sha256(data).hexdigest() != cursor:
                    raise ValueError('Observation archive SHA-256 mismatch')
                page = json.loads(data)
                if start is None:
                    start = page.get('start')
                    if type(start) is not int or start <= 0:
                        raise ValueError('Invalid pinned observation archive boundary')
                if (page.get('version') != 1 or page.get('provenance') != 'd1-first-seen'
                        or page.get('start') != start or not isinstance(page['rows'], list)
                        or not 0 < len(page['rows']) <= 128):
                    raise ValueError('Invalid observation archive page')
                prior = page['after']
                for row in page['rows']:
                    key, clock = row['source_key'], row['open_time']
                    seen, digest, raw = row['d1_first_seen_ms'], row['digest'], row['payload']
                    identity = [seen, key, clock, digest]
                    if (not SERIES.fullmatch(key) or type(clock) is not int or type(seen) is not int
                            or seen < start or clock <= 0 or seen < clock or identity <= prior
                            or sha256(raw.encode('utf-8')).hexdigest() != digest
                            ):
                        raise ValueError('Observation identity, order or payload mismatch')
                    source, frame = key.split('/')
                    payload = json.loads(raw)
                    step = FRAMES[frame] * 60000
                    if (payload.get('source') != LABELS[source] or payload.get('instrument') != 'XAU/USD'
                            or payload.get('openTime') != clock or clock % step or clock + step > seen
                            or payload.get('isOpen') is not False or payload.get('providerIsOpen') is not False):
                        raise ValueError('Observation payload differs from series or closed clock')
                    conn.execute('INSERT INTO observations VALUES(?,?,?,?,?)', (key, clock, digest, raw, seen))
                    prior = identity
                    count += 1
                if expected is not None and expected != prior:
                    raise ValueError('Disconnected observation archive cursor')
                expected, cursor = page['after'], page['previous']
                if cursor is not None and (not isinstance(cursor, str) or not DIGEST.fullmatch(cursor)):
                    raise ValueError('Invalid previous-page digest')
                pages += 1
            if expected != [start, '', 0, '']:
                raise ValueError('Incomplete observation archive chain')
            conn.execute('INSERT INTO receipt VALUES(?,?,?,?)', (tip, start, count, pages))
            conn.commit()
        finally:
            conn.close()
        # The hard link publishes atomically and fails if a different process
        # has created the destination while this restore was running.
        os.link(staged, output)
    return {'tip': tip, 'startMs': start, 'pages': pages, 'rows': count}


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('output', type=Path)
    parser.add_argument('--pinned-tip')
    args = parser.parse_args()
    print(json.dumps(restore(args.output, pinned_tip=args.pinned_tip), sort_keys=True))
