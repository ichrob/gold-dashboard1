"""Cloudflare-backed source statistics for the authenticated checkpoint endpoint."""
import json
import os
from urllib.error import HTTPError
from urllib.request import Request, build_opener

from bob_auth import NoRedirect
import candle_reliability as candles
from json_egress_counter import EgressCounter

ENDPOINT = 'https://bob-source-state.robsimon.workers.dev/v1/statistics'
_TRANSFER = EgressCounter(routes={'/put-acknowledged', '/put-skipped-replay'})


def _record_transfer(category, size):
    # Body bytes of acknowledged PUTs only; replay skips count as zero bytes.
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
    try:
        with build_opener(NoRedirect()).open(req, timeout=3) as response:
            if method == 'PUT':
                if response.status != 204:
                    raise OSError('Source state write was not acknowledged')
                _record_transfer('/put-acknowledged', len(data))
                return
            raw = response.read(1048577)
            if len(raw) > 1048576:
                raise OSError('Source state exceeds interface limit')
            return json.loads(raw)
    except HTTPError as exc:
        # Preserve the upstream status before the public push handler maps it to 500.
        # Never log URLs, headers, bodies, tokens, or an expected CAS conflict.
        if exc.code != 409 and method in ('GET', 'PUT'):
            status = exc.code if type(exc.code) is int and 100 <= exc.code <= 599 else 'unknown'
            print(f'BOB_SOURCE_D1_HTTP method={method} status={status}', flush=True)
        raise


def handle(action, payload, db):
    token = os.environ['BOB_SOURCE_D1_TOKEN']
    if action == 'write':
        owner, data = candles.statistics_input(payload)
    for _ in range(3):
        row = exchange('GET', token)
        if row is None:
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
