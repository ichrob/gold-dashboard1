"""Drain committed XAUS H1 revision references into Bob's private external archive."""
import json
import logging
import os
import threading
from urllib.request import Request, build_opener

from bob_auth import NoRedirect

_gate = threading.Lock()
URL = 'https://bob-source-state.robsimon.workers.dev/v1/candle-originals/xaus/1h'


def init(conn):
    conn.execute("""CREATE TABLE IF NOT EXISTS bob_xaus_h1_pending_originals (
        open_time bigint NOT NULL, fingerprint text NOT NULL,
        PRIMARY KEY(open_time,fingerprint))""")


def send(rows):
    body = json.dumps(rows, sort_keys=True, separators=(',', ':'), allow_nan=False).encode()
    req = Request(URL, data=body, method='POST', headers={
        'Authorization': 'Bearer ' + os.environ['BOB_SOURCE_D1_TOKEN'],
        'Content-Type': 'application/json', 'User-Agent': 'Bob-Candle-Originals/1'})
    with build_opener(NoRedirect()).open(req, timeout=8) as response:
        ack = json.loads(response.read(32769))
    if ack != [[row['open_time'], row['fingerprint'], row['recorded_at']] for row in rows]:
        raise ValueError('External original receipt differs')


def drain(connect, deliver=send):
    for _ in range(4):
        with connect() as conn:
            conn.execute("SET LOCAL statement_timeout='1500ms'")
            batch = conn.execute("""SELECT p.open_time,p.fingerprint,e.payload,
                encode(sha256(convert_to(e.payload::text,'UTF8')),'hex') AS actual,
                to_char(e.recorded_at AT TIME ZONE 'UTC','YYYY-MM-DD"T"HH24:MI:SS.US"Z"')
                FROM bob_xaus_h1_pending_originals p
                JOIN bob_candle_evidence e ON e.source_key='xaus/1h'
                    AND e.open_time=p.open_time AND e.fingerprint=p.fingerprint
                ORDER BY p.open_time,p.fingerprint LIMIT 16""").fetchall()
        if not batch:
            return
        if any(fingerprint != actual for _, fingerprint, _, actual, _ in batch):
            raise ValueError('Stored original fingerprint differs')
        rows = [dict(source_key='xaus/1h',open_time=t,fingerprint=f,payload=p,recorded_at=at)
                for t,f,p,_,at in batch]
        deliver(rows)
        with connect() as conn:
            conn.execute("SET LOCAL statement_timeout='1500ms'")
            conn.execute("""DELETE FROM bob_xaus_h1_pending_originals p
                USING unnest(%s::bigint[],%s::text[]) AS ack(t,f)
                WHERE p.open_time=ack.t AND p.fingerprint=ack.f""",
                ([r['open_time'] for r in rows], [r['fingerprint'] for r in rows]))
            conn.commit()
        if len(rows) < 16:
            return


def wake(connect):
    if not _gate.acquire(blocking=False):
        return
    def run():
        try:
            drain(connect)
        except Exception as exc:
            logging.getLogger(__name__).warning('BOB_XAUS_ORIGINAL_DELIVERY_PENDING %s', type(exc).__name__)
        finally:
            _gate.release()
    try:
        threading.Thread(target=run, name='bob-original-delivery', daemon=True).start()
    except RuntimeError:
        _gate.release()
        raise
