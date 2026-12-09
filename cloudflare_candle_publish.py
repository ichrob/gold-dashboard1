"""Transfer one committed BiQuote checkpoint from the archive worker to D1."""
import argparse
import hashlib
import hmac
import json
import os
from urllib.error import HTTPError
from urllib.request import Request, build_opener

from bob_auth import NoRedirect
from candle_reliability import FRAMES, validated
from cloudflare_candle_delta import canonical, digest

# Select a fixed endpoint at the transport boundary, including direct readers.
_CANDLE_PATHS = {
    'biquote/1m': '/v1/candles/biquote/1m',
    'biquote/5m': '/v1/candles/biquote/5m',
    'biquote/15m': '/v1/candles/biquote/15m',
    'biquote/30m': '/v1/candles/biquote/30m',
    'biquote/1h': '/v1/candles/biquote/1h',
    'biquote/4h': '/v1/candles/biquote/4h',
    'xaus/1m': '/v1/candles/xaus/1m',
    'xaus/5m': '/v1/candles/xaus/5m',
    'xaus/15m': '/v1/candles/xaus/15m',
    'xaus/30m': '/v1/candles/xaus/30m',
    'xaus/1h': '/v1/candles/xaus/1h',
    'xaus/4h': '/v1/candles/xaus/4h',
}


def exchange(key, token, method, packet=None):
    if not isinstance(key, str) or key not in _CANDLE_PATHS:
        raise ValueError('Unsupported candle endpoint')
    if method not in ('GET', 'HEAD', 'PUT', 'POST'):
        raise ValueError('Unsupported candle method')
    url = 'https://bob-source-state.robsimon.workers.dev' + _CANDLE_PATHS[key]
    body = None if packet is None else canonical(packet).encode('ascii')
    req = Request(url, data=body, method=method, headers={
        'Authorization': 'Bearer ' + token, 'Content-Type': 'application/json',
        'Accept': 'application/json', 'User-Agent': 'Bob-Candle-Checkpoint/1.0'})
    try:
        with build_opener(NoRedirect()).open(req, timeout=15) as response:
            if method == 'HEAD':
                return {'digest': response.headers['ETag'].strip('"'),
                        'revision': int(response.headers['X-Bob-Revision'])}
            data = response.read(2500001)
            if len(data) > 2500000:
                raise ValueError('Oversized D1 response')
            return json.loads(data)
    except HTTPError as exc:
        if exc.code == 404 and method == 'HEAD':
            return None
        raise


def verified_rows(key, snapshot):
    """Return closed source rows after verifying the committed D1 window."""
    head, rows = snapshot['head'], snapshot['rows']
    if (not isinstance(rows, list) or not 1 <= len(rows) <= 2000 or
            head['row_count'] != len(rows) or type(head['revision']) is not int or head['revision'] < 1):
        raise ValueError('Invalid external candle window')
    digest = hashlib.sha256(('[' + ','.join(rows) + ']').encode('utf-8')).hexdigest()
    if not hmac.compare_digest(digest, head['digest']):
        raise ValueError('External candle checksum mismatch')
    parsed = [json.loads(row) for row in rows]
    if parsed[-1]['openTime'] != head['latest']:
        raise ValueError('External candle clock mismatch')
    return validated(key, parsed)


def publish(key, token, rows, head):
    if key not in {'biquote/' + frame for frame in FRAMES}:
        raise ValueError('Unsupported source')
    rows = validated(key, rows)
    if not rows:
        raise ValueError('Empty source checkpoint')
    target = digest(rows)
    if head is None or head['digest'] != target:
        previous, revision = [], 0
        if head is not None:
            saved = exchange(key, token, 'GET')
            if any(saved['head'][k] != head[k] for k in ('digest', 'revision')):
                raise ValueError('D1 changed during source capture')
            previous, revision = saved['rows'], saved['head']['revision']
            if digest(validated(key, [json.loads(row) for row in previous])) != saved['head']['digest']:
                raise ValueError('Previous checkpoint failed verification')
        ack = exchange(key, token, 'PUT', {'revision': revision, 'previous': previous,
                                           'rows': [canonical(row) for row in rows]})
        if ack['digest'] != target:
            raise ValueError('D1 did not acknowledge source digest')
    saved = exchange(key, token, 'GET')
    if saved['rows'] != [canonical(row) for row in rows] or saved['head']['digest'] != target:
        raise ValueError('D1 readback differs from source')
    return {'key': key, 'rows': len(rows), 'digest': target, 'revision': saved['head']['revision']}


def transfer(key, *, bootstrap_only=False):
    token = os.environ['BOB_SOURCE_D1_TOKEN']
    head = exchange(key, token, 'HEAD')
    if bootstrap_only and head is not None:
        return {'key': key, 'status': 'already-initialized', 'revision': head['revision']}
    import psycopg
    with psycopg.connect(os.environ['DATABASE_URL'], connect_timeout=5,
                         options='-c default_transaction_read_only=on -c statement_timeout=5000') as conn:
        row = conn.execute('SELECT payload FROM bob_candle_checkpoints WHERE key=%s', (key,)).fetchone()
    if row is None:
        raise ValueError('Source checkpoint unavailable')
    return publish(key, token, row[0], head)


def start_if_enabled():
    key = os.environ.get('BOB_D1_CANDLE_BOOTSTRAP')
    if key not in {'biquote/' + frame for frame in FRAMES}:
        return
    import threading

    def run():
        try:
            print('BOB_D1_CANDLE_BOOTSTRAP', json.dumps(transfer(key, bootstrap_only=True)), flush=True)
        except Exception as exc:
            print('BOB_D1_CANDLE_BOOTSTRAP', key, type(exc).__name__,
                  getattr(exc, 'code', None), flush=True)

    threading.Thread(target=run, name='candle-d1-bootstrap', daemon=True).start()


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('key', choices=['biquote/' + frame for frame in FRAMES])
    print(json.dumps(transfer(parser.parse_args().key)))
