"""Install and verify the single retained product checkpoint on Bob's Free Turso database."""
import base64
import gzip
import hashlib
import io
import json
import os
from datetime import datetime
from urllib.request import Request, build_opener

from history_turso_index import NoRedirect, URL

KEY = hashlib.sha256(b'product-audit/committed-original/v1').hexdigest()
TABLE = 'bob_product_proof_checkpoint_v1'
SOURCE = 'bob_current_status_v2'
LIMIT = 2_000_000
GUARD = f"name='product-audit' AND key='{KEY}'"


def statements():
    yield f"""CREATE TABLE IF NOT EXISTS {TABLE} (
        id INTEGER PRIMARY KEY CHECK(id=1),
        ord TEXT NOT NULL, stamp TEXT NOT NULL, payload TEXT NOT NULL)"""
    conflict = f""" ON CONFLICT(id) DO UPDATE SET ord=excluded.ord,
        stamp=excluded.stamp,payload=excluded.payload WHERE excluded.ord>{TABLE}.ord"""
    for event in ('INSERT', 'UPDATE'):
        yield f"""CREATE TRIGGER IF NOT EXISTS bob_product_proof_checkpoint_{event.lower()}_v1
            AFTER {event} ON {SOURCE}
            WHEN NEW.name='product-audit' AND NEW.key='{KEY}'
            BEGIN
                INSERT INTO {TABLE}(id,ord,stamp,payload) VALUES(1,NEW.ord,NEW.stamp,NEW.payload)
                {conflict};
            END"""
    # Bootstrap after both triggers are installed. A concurrent newer write wins.
    yield f"""INSERT INTO {TABLE}(id,ord,stamp,payload)
        SELECT 1,ord,stamp,payload FROM {SOURCE} WHERE {GUARD} {conflict}"""


def query(sql, *, rows=False):
    data = {'requests':[{'type':'execute','stmt':{'sql':sql,'want_rows':rows}}, {'type':'close'}]}
    request = Request(URL, data=json.dumps(data).encode(), headers={
        'Authorization':'Bearer '+os.environ['TURSO_AUTH_TOKEN'], 'Content-Type':'application/json'})
    with build_opener(NoRedirect()).open(request, timeout=15) as response:
        raw = response.read(500001)
    if len(raw)>500000:
        raise ValueError('Oversize checkpoint response')
    result = json.loads(raw)['results'][0]
    if result['type'] != 'ok':
        raise RuntimeError('Turso checkpoint operation failed')
    return result['response']['result']['rows']


def verify(stamp, payload):
    packet = json.loads(payload)
    if packet['format'] != 'gzip-json-v1':
        raise ValueError('Unexpected checkpoint format')
    packed = base64.b64decode(packet['data'], validate=True)
    if len(packed)>256000:
        raise ValueError('Oversize compressed checkpoint')
    with gzip.GzipFile(fileobj=io.BytesIO(packed)) as stream:
        raw = stream.read(LIMIT+1)
    if len(raw)>LIMIT or hashlib.sha256(raw).hexdigest()!=packet['sha256']:
        raise ValueError('Checkpoint integrity mismatch')
    report = json.loads(raw)
    source = datetime.fromisoformat(packet['sourceAt'])
    if (source.utcoffset() is None or source.timestamp()!=float(stamp)
            or report.get('lastCheckedAt')!=packet['sourceAt'] or report.get('status')!='ok'
            or type(report.get('items')) is not list or report.get('total')!=len(report['items'])):
        raise ValueError('Source identity mismatch')
    return {'sourceAt':packet['sourceAt'], 'products':len(report['items']),
            'originalBytes':len(raw), 'gzipBytes':len(packed)}


if __name__=='__main__':
    for sql in statements():
        query(sql)
    found = query(f'SELECT stamp,payload FROM {TABLE} WHERE id=1',rows=True)
    if len(found)!=1:
        raise RuntimeError('No retained external product proof')
    print(json.dumps(verify(*(col['value'] for col in found[0]))))
