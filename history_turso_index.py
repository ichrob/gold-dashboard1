"""Index original diagnosis events in Turso using bounded, retryable batches."""
import json
import os
from urllib.request import HTTPRedirectHandler, Request, build_opener

URL = 'https://bob-operations-staging-ichrob.aws-eu-central-1.turso.io/v2/pipeline'
TABLE = 'bob_history_original_refs_v1'
DDL = f"""CREATE TABLE IF NOT EXISTS {TABLE}(
    event_id TEXT PRIMARY KEY, recorded_at TEXT NOT NULL, content_hash TEXT NOT NULL,
    archive_hash TEXT NOT NULL, segment INTEGER NOT NULL, archive_at TEXT NOT NULL)"""


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args):
        return None


def execute(sql, values=(), *, want_rows=False):
    args = [{'type':'integer', 'value':str(v)} if type(v) is int
            else {'type':'text', 'value':v} for v in values]
    data = {'requests':[{'type':'execute','stmt':{'sql':sql,'args':args,'want_rows':want_rows}}, {'type':'close'}]}
    request = Request(URL, data=json.dumps(data).encode(), headers={
        'Authorization':'Bearer '+os.environ['TURSO_AUTH_TOKEN'], 'Content-Type':'application/json'})
    with build_opener(NoRedirect()).open(request, timeout=12) as response:
        reply = json.loads(response.read(65536))
    if reply['results'][0]['type'] != 'ok':
        raise RuntimeError('Turso history index unavailable')
    if want_rows:
        return reply['results'][0]['response']['result']['rows']


def write(rows, archive_hash, segment, archive_at):
    if not rows:
        return
    if len(rows) > 100:
        raise ValueError('Oversize Turso batch')
    values = []
    for event_id, recorded_at, content_hash in rows:
        values.extend((event_id, recorded_at.isoformat(), content_hash, archive_hash, segment, archive_at))
    placeholders = ','.join(['(?,?,?,?,?,?)'] * len(rows))
    execute(f"""INSERT INTO {TABLE}(event_id,recorded_at,content_hash,archive_hash,segment,archive_at)
        VALUES {placeholders} ON CONFLICT(event_id) DO UPDATE SET
        recorded_at=excluded.recorded_at,content_hash=excluded.content_hash,archive_hash=excluded.archive_hash,
        segment=excluded.segment,archive_at=excluded.archive_at
        WHERE excluded.archive_at>{TABLE}.archive_at AND
          (excluded.content_hash<>{TABLE}.content_hash OR excluded.recorded_at<>{TABLE}.recorded_at)""", values)
