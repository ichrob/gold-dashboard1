"""Identify the exact candle inputs consumed by one research run."""
import hashlib
import json
from urllib.parse import urlencode
from urllib.request import Request

PRICE_FIELDS = ('open', 'high', 'low', 'close')


def encode(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True,
                      separators=(',', ':'), allow_nan=False).encode()


def digest(value):
    return hashlib.sha256(encode(value)).hexdigest()


def capture(rows):
    pins = []
    for row in rows:
        floats = [field for field in PRICE_FIELDS if type(row.get(field)) is float]
        pins.append([row['openTime'], floats, digest(row)])
    return {'version': 1, 'inputsSha256': digest(rows), 'pins': pins}


def resolve(selection, revisions):
    if selection.get('version') != 1:
        raise ValueError('Unknown candle selection format')
    by_time = {}
    for revision in revisions:
        by_time.setdefault(revision['open_time'], []).append(revision['payload'])
    rows = []
    for clock, floats, expected in selection['pins']:
        for payload in by_time.get(clock, []):
            row = dict(payload)
            if row.get('openTime') != clock:
                continue
            for field in PRICE_FIELDS:
                value = row.get(field)
                if field in floats and type(value) is int and int(float(value)) == value:
                    row[field] = float(value)
                elif field not in floats and type(value) is float and value.is_integer():
                    row[field] = int(value)
            if digest(row) == expected:
                rows.append(row)
                break
        else:
            raise ValueError(f'Missing pinned candle revision at {clock}')
    if digest(rows) != selection['inputsSha256']:
        raise ValueError('Ordered candle inputs differ')
    return rows


def read_external(selection, key, manifest, as_of, opener, token, *, require_d1_at_decision=False):
    from gold_research_archive_parity import BASE, HEX64, MAX_BYTES
    from datetime import timezone
    from candle_reliability import FRAMES, KEYS
    if (key not in KEYS or not HEX64.fullmatch(manifest)
            or as_of.tzinfo is None or not token):
        raise ValueError('Invalid candle archive request')
    stamp = as_of.astimezone(timezone.utc).strftime('%Y-%m-%dT%H:%M:%S.%fZ')
    step = FRAMES[key.split('/')[1]] * 60000
    windows = {}
    for clock, _, _ in selection['pins']:
        if type(clock) is not int or clock <= 0 or clock % step:
            raise ValueError('Invalid candle time')
        windows.setdefault(clock // (64 * step), []).append(clock)
    revisions = []
    for clocks in windows.values():
        first, last = min(clocks), max(clocks)
        query = urlencode(dict(manifest=manifest, asOf=stamp, firstOpenTime=first,
                               beforeOpenTime=last + step))
        request = Request(BASE + key + '/page?' + query, headers={
            'Authorization': 'Bearer ' + token, 'User-Agent': 'Bob-Private-Candle-History/1'})
        with opener.open(request, timeout=15) as response:
            raw = response.read(MAX_BYTES + 1)
        if len(raw) > MAX_BYTES:
            raise ValueError('External candle page too large')
        page = json.loads(raw)
        if (page['key'], page['manifest'], page['asOf'], page['firstOpenTime'],
                page['lastOpenTime']) != (key, manifest, stamp, first, last):
            raise ValueError('External candle page does not match request')
        for row in page['archiveRevisions']:
            if (row['source_key'] != key or not first <= row['open_time'] <= last
                    or row['recorded_at'] > stamp):
                raise ValueError('Out-of-scope candle revision')
            if not require_d1_at_decision:
                revisions.append(row)
        for row in page.get('d1Revisions', []):
            clock, raw = row['open_time'], row['payload']
            seen = row['d1_first_seen_ms']
            if (type(clock) is not int or not first <= clock <= last
                    or type(seen) is not int or not 0 < seen <= int(as_of.timestamp() * 1000)
                    or not isinstance(raw, str)
                    or hashlib.sha256(raw.encode()).hexdigest() != row['digest']):
                raise ValueError('Invalid external candle revision')
            payload = json.loads(raw)
            if not isinstance(payload, dict) or payload.get('openTime') != clock:
                raise ValueError('Invalid external candle payload')
            revisions.append({'open_time': clock, 'payload': payload})
    return resolve(selection, revisions)
