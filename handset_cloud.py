"""Private D1 storage for validated handset data. PostgreSQL owns pairing and run receipts."""
import hashlib
import json
import os
from urllib.request import Request, build_opener

from bob_auth import NoRedirect

URL = 'https://bob-source-state.robsimon.workers.dev/v1/handset'


def enabled():
    return bool(os.environ.get('BOB_SOURCE_D1_TOKEN'))


def encode(value):
    return json.dumps(value, sort_keys=True, allow_nan=False, separators=(',', ':'))


def exchange(op, **args):
    body = encode(dict(op=op, **args)).encode()
    req = Request(URL, data=body, headers={'Content-Type':'application/json',
                  'User-Agent':'Bob-Handset-Archive/1.0',
                  'Authorization':'Bearer ' + os.environ['BOB_SOURCE_D1_TOKEN']})
    with build_opener(NoRedirect()).open(req, timeout=5) as response:
        raw = response.read(2500001)
        if len(raw) > 2500000:
            raise OSError('Oversized handset response')
        return json.loads(raw)


def scope(digest, created):
    return hashlib.sha256((digest + '/' + created.isoformat()).encode()).hexdigest()


def store_run(run):
    if not enabled():
        return run
    payload = encode(run)
    digest = hashlib.sha256(payload.encode()).hexdigest()
    if exchange('run-put', digest=digest, payload=payload) is not True:
        raise OSError('Run archive write unconfirmed')
    return {'d1Digest':digest, 'transferHash':run['transferHash']}


def resolve(rows):
    keys = list(dict.fromkeys(row[0]['d1Digest'] for row in rows if 'd1Digest' in row[0]))
    if not keys:
        return rows
    restored = {}
    for index in range(0, len(keys), 10):
        batch = keys[index:index+10]
        values = exchange('run-get', keys=batch)
        for key in batch:
            raw = values.get(key)
            if not isinstance(raw,str) or hashlib.sha256(raw.encode()).hexdigest() != key:
                raise OSError('Run archive read unconfirmed')
            restored[key] = json.loads(raw)
    return [(restored[row[0]['d1Digest']],) if 'd1Digest' in row[0] else row for row in rows]


def start_maintenance(db):
    if not enabled():
        return
    import threading
    import time

    def migrate():
        cursor = ''
        while True:
            try:
                with db() as conn:
                    pending = conn.execute('SELECT scope FROM bob_handset_cleanup LIMIT 4 FOR UPDATE SKIP LOCKED').fetchall()
                    for (retired,) in pending:
                        exchange('erase',scope=retired)
                        conn.execute('DELETE FROM bob_handset_cleanup WHERE scope=%s',(retired,))
                    rows = conn.execute('SELECT batch_id,payload FROM bob_android_read_runs WHERE batch_id>%s ORDER BY batch_id LIMIT 4', (cursor,)).fetchall() if cursor is not None else []
                    for key, original in rows:
                        if 'd1Digest' in original or 'transferHash' not in original:
                            continue
                        pointer = store_run(original)
                        if resolve([(pointer,)])[0][0] != original:
                            raise OSError('Historical run verification failed')
                        conn.execute('UPDATE bob_android_read_runs SET payload=%s::jsonb WHERE batch_id=%s AND payload=%s::jsonb',
                                     (encode(pointer),key,encode(original)))
                    conn.commit()
                    cursor = rows[-1][0] if rows else None
            except Exception as exc:
                print('BOB_HANDSET_D1 maintenance_deferred='+type(exc).__name__,flush=True)
                time.sleep(60)
                continue
            time.sleep(3 if rows or pending else 300)
    threading.Thread(target=migrate, name='handset-archive', daemon=True).start()
