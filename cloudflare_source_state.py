"""Cloudflare-backed source statistics for the authenticated checkpoint endpoint."""
import gzip
import io
import json
import os
from urllib.error import HTTPError
from urllib.request import Request, build_opener

from bob_auth import NoRedirect
import candle_reliability as candles
from json_egress_counter import EgressCounter

ENDPOINT = 'https://bob-source-state.robsimon.workers.dev/v1/statistics'
MAX_STATE_BYTES = 1024 * 1024
_TRANSFER = EgressCounter(routes={'/put-acknowledged', '/put-skipped-replay',
                                  '/get-identity', '/get-gzip', '/get-gzip-decoded'})


def _record_transfer(category, size):
    # Body bytes only. Replay skips count as zero bytes.
    # No credentials, payloads, new requests, or persistent writes.
    try:
        report = _TRANSFER.record(category, size)
        if report is not None:
            print('BOB_SOURCE_STATE_EGRESS ' + json.dumps(report, separators=(',', ':')), flush=True)
    except Exception:
        pass


def exchange(method, token, packet=None):
    data = None if packet is None else json.dumps(packet, allow_nan=False, separators=(',', ':')).encode()
    req = Request(ENDPOINT, data=data, method=method, headers={
        'Authorization': 'Bearer ' + token, 'Content-Type': 'application/json',
        'User-Agent': 'Bob-Source-State/1.0'})
    if method == 'GET':
        req.add_header('Accept-Encoding', 'gzip')
    try:
        with build_opener(NoRedirect()).open(req, timeout=3) as response:
            if method == 'PUT':
                if response.status != 204:
                    raise OSError('Source state write was not acknowledged')
                _record_transfer('/put-acknowledged', len(data))
                return
            encoding = response.headers.get('Content-Encoding', 'identity').strip().lower()
            if encoding not in ('gzip', 'identity'):
                raise OSError('Unsupported source state encoding')
            # Allow framing overhead on an incompressible, maximum-size snapshot.
            wire_limit = MAX_STATE_BYTES + (4096 if encoding == 'gzip' else 0)
            raw = response.read(wire_limit + 1)
            if len(raw) > wire_limit:
                raise OSError('Source state exceeds interface limit')
            wire_bytes = len(raw)
            if encoding == 'gzip':
                with gzip.GzipFile(fileobj=io.BytesIO(raw)) as stream:
                    raw = stream.read(MAX_STATE_BYTES + 1)
                if len(raw) > MAX_STATE_BYTES:
                    raise OSError('Source state exceeds interface limit')
            result = json.loads(raw)
            _record_transfer('/get-' + encoding, wire_bytes)
            if encoding == 'gzip':
                _record_transfer('/get-gzip-decoded', len(raw))
            return result
    except HTTPError as exc:
        # Preserve the upstream status before the public push handler maps it to 500.
        # Never log URLs, headers, bodies, tokens, or an expected CAS conflict.
        if exc.code != 409 and method in ('GET', 'PUT'):
            status = exc.code if type(exc.code) is int and 100 <= exc.code <= 599 else 'unknown'
            print(f'BOB_SOURCE_D1_HTTP method={method} status={status}', flush=True)
        raise


def handle(action, payload, db, *, token=None):
    token = token or os.environ['BOB_SOURCE_D1_TOKEN']
    if action == 'write':
        owner, data = candles.statistics_input(payload)
    for _ in range(3):
        row = exchange('GET', token)
        if row is None:
            if db is None:
                raise OSError("Source statistics have not been initialized")
            # Import the last committed state exactly once, before accepting writes.
            with db() as conn:
                record = conn.execute('SELECT owner_started FROM bob_source_reliability WHERE id=1 FOR SHARE').fetchone()
                previous_owner = record[0] if record else 0
                saved = candles.source_reliability_store.read(conn)
            revision = 0
        else:
            saved, previous_owner, revision = row['payload'], row['owner'], row['revision']
        if action == 'read' and revision:
            return {'statistics': saved}
        if action == 'write' and owner < previous_owner:
            return {'ok': True, 'statistics': saved}
        current_owner = previous_owner
        if action == 'write':
            _, accepted = candles.apply_statistics(saved, payload, data)
            current_owner = owner
            # A validated replay with no new observation and the same owner
            # is already acknowledged by the existing committed GET snapshot.
            # Never skip initialization, ownership transitions or new clocks.
            if revision > 0 and owner == previous_owner and accepted == 0:
                _record_transfer('/put-skipped-replay', 0)
                return {'ok': True, 'statistics': saved, 'acceptsObservationPair': True,
                        'sourceLayout': 'cloudflare-d1', 'acceptedObservations': 0}
        try:
            exchange('PUT', token, {'payload': saved, 'revision': revision, 'owner': current_owner})
        except HTTPError as exc:
            if exc.code == 409:
                continue
            raise
        if action == 'read':
            return {'statistics': saved}
        return {'ok': True, 'statistics': saved, 'acceptsObservationPair': True,
                'sourceLayout': 'cloudflare-d1', 'acceptedObservations': accepted}
    raise OSError('Concurrent source state update')
