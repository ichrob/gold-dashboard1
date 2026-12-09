"""Read the same provider response as the external candle collector."""
import hashlib
import json
import os
import threading
import time
from urllib.parse import urlencode
from urllib.request import Request, build_opener

from bob_auth import NoRedirect


# Revisions already acknowledged by the provider collector on the D1 primary.
# Copy the small map into the same dispatch as the market inputs.
_revisions = {}
_revision_lock = threading.Lock()


def collector_revisions():
    with _revision_lock:
        return _revisions.copy()


def enabled(source, frame):
    return bool(os.environ.get('CANDLE_OBSERVATION_TOKEN') or
                (source == 'xaus' and frame in ('5m', '15m', '30m') and os.environ.get('XAUS_OBSERVATION_TOKEN')))


def fetch(source, frame, chart_range, minutes, retries, timeout):
    key = source + '/' + frame
    token = os.environ.get('CANDLE_OBSERVATION_TOKEN')
    if token:
        route = 'provider-observation/' + key
    elif source == 'xaus' and frame in ('5m', '15m', '30m'):
        token = os.environ['XAUS_OBSERVATION_TOKEN']
        route = 'xaus-observation/' + frame
    else:
        raise ValueError('External observation route is not configured')
    packet_interval = '1h' if key == 'xaus/4h' else frame
    url = 'https://bob-source-state.robsimon.workers.dev/v1/' + route
    if chart_range is not None:
        url += '?' + urlencode({'range': chart_range})
    req = Request(url, headers={'Authorization': 'Bearer ' + token,
                                'User-Agent': 'Bob-Provider-Observation/1', 'Accept': 'application/json'})
    step = minutes * 60000
    for attempt in range(retries + 1):
        try:
            with build_opener(NoRedirect()).open(req, timeout=timeout) as response:
                body = response.read(4_100_001)
            if len(body) > 4_100_000:
                raise ValueError('Oversized external observation')
            data = json.loads(body)
            receipt, packet, observed = data['receipt'], data['packet'], data['observed']
            if (receipt['sourceKey'] != key or receipt['revision'] < 1
                    or packet['interval'] != packet_interval or type(observed) is not int
                    or observed // step != int(time.time()*1000) // step):
                raise ValueError('Unconfirmed external candle observation')
            revision = receipt['revision']
            if type(revision) is int and (source == 'biquote' or key == 'xaus/1h'):
                with _revision_lock:
                    _revisions[key] = max(_revisions.get(key, 0), revision)
            return packet
        except (OSError, KeyError, TypeError, ValueError) as exc:
            if attempt == retries:
                raise RuntimeError('External candle observation unavailable') from exc
            time.sleep(0.6 * (attempt + 1))


def confirm_revisions(key, rows):
    """Confirm each changed closed candle against immutable external revisions."""
    token = os.environ['CANDLE_OBSERVATION_TOKEN']
    url = 'https://bob-source-state.robsimon.workers.dev/v1/candle-proof/' + key
    opener = build_opener(NoRedirect())
    for offset in range(0, len(rows), 128):
        packet = rows[offset:offset + 128]
        body = json.dumps(packet, ensure_ascii=True, allow_nan=False, separators=(',', ':')).encode()
        req = Request(url, data=body, method='POST', headers={
            'Authorization': 'Bearer ' + token, 'Content-Type': 'application/json',
            'User-Agent': 'Bob-Provider-Observation/1'})
        with opener.open(req, timeout=10) as response:
            receipt = json.loads(response.read(2048))
        if receipt != {'key': key, 'matched': len(packet), 'digest': hashlib.sha256(body).hexdigest()}:
            raise ValueError('External revision receipt differs from requested candles')
