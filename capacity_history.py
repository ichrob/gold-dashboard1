"""Compressed immutable PostgreSQL capacity measurements held by Cloudflare."""
import base64
from datetime import datetime
import gzip
import io
import json
import threading
import time
from urllib.request import Request, build_opener
from urllib.error import HTTPError
import os
from bob_auth import NoRedirect

URL = 'https://bob-source-state.robsimon.workers.dev/v1/capacity'


def query(op, **args):
    data = json.dumps({'op':op, **args}, separators=(',',':')).encode()
    req = Request(URL, data=data, headers={'Content-Type':'application/json', 'User-Agent':'Bob-Capacity/1.0',
                  'Authorization':'Bearer '+os.environ['BOB_SOURCE_D1_TOKEN']})
    with build_opener(NoRedirect()).open(req,timeout=8) as response:
        raw = response.read(900001)
    if len(raw)>900000:
        raise ValueError('Oversized capacity response')
    return json.loads(raw)


def encode(row):
    values = [*row[:5],row[5].isoformat()]
    raw = json.dumps(values, ensure_ascii=False, sort_keys=True, separators=(',',':'), allow_nan=False).encode()
    return {'slot':row[0], 'packed':base64.b64encode(gzip.compress(raw,mtime=0)).decode('ascii')}


def unpack(row):
    with gzip.GzipFile(fileobj=io.BytesIO(base64.b64decode(row['packed'],validate=True))) as source:
        raw = source.read(2000001)
    if len(raw)>2000000:
        raise ValueError('Oversized capacity sample')
    value = json.loads(raw)
    if len(value)!=6 or value[0]!=row['slot']:
        raise ValueError('Capacity slot mismatch')
    return (*value[:5],datetime.fromisoformat(value[5]))


def rows(slots):
    values = []
    for index in range(0,len(slots),6):
        group=slots[index:index+6]
        chunk=[unpack(row) for row in query('get',slots=group)]
        if {r[0] for r in chunk} != set(group):
            raise ValueError('Incomplete Cloudflare capacity history')
        values.extend(chunk)
    return values


def stored_slot(slot):
    """Match the most recent 336 slots; tolerate the previous worker on rollout."""
    try:
        stored = query('contains', slot=slot)
    except HTTPError as exc:
        if exc.code != 400:
            raise
        # The old worker returns 400 for the unknown operation. Keep its
        # exact list semantics during a staggered rollout, not on outages.
        return slot in query('slots')
    if type(stored) is not bool:
        raise ValueError('Invalid capacity membership response')
    return stored


def start(database):
    import storage_budget
    def loop():
        while True:
            now=time.time()
            slot=int(now//1800)*1800
            delay=60
            try:
                stored = stored_slot(slot)
                if not stored:
                    with database() as conn:
                        storage_budget.maybe_observe(conn,now)
                    stored = stored_slot(slot)
                if stored:
                    delay=max(1,slot+1800-time.time())
            except Exception as exc:
                print('BOB_CAPACITY_EXTERNAL error='+type(exc).__name__,flush=True)
            time.sleep(delay)
    threading.Thread(target=loop,name='bob-capacity-history',daemon=True).start()
