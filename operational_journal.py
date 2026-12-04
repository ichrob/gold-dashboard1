"""Authoritative Cloudflare journal for operational health and transport events."""
import json
import os
from urllib.request import Request, build_opener

from bob_auth import NoRedirect

URL = 'https://bob-source-state.robsimon.workers.dev/v1/operations'
STAGES = ('health', 'transport', 'push-delivery')


def enabled():
    return bool(os.environ.get('BOB_SOURCE_D1_TOKEN'))


def exchange(body):
    return call(URL, body)


def call(url, body):
    if url not in (URL, "https://bob-source-state.robsimon.workers.dev/v1/ledger"):
        raise ValueError("Unknown operations service")
    req = Request(url, method='POST', data=json.dumps(body, allow_nan=False).encode(),
                  headers={'Content-Type': 'application/json', 'User-Agent': 'Bob-Operations/1.0',
                           'Authorization': 'Bearer ' + os.environ['BOB_SOURCE_D1_TOKEN']})
    with build_opener(NoRedirect()).open(req, timeout=6) as response:
        raw = response.read(500001)
    if len(raw) > 500000:
        raise ValueError('Oversized operations response')
    return json.loads(raw)


def store(event):
    if event['stage'] not in STAGES or not enabled():
        return False
    if exchange({'op': 'put', 'event': event}) is not True:
        raise OSError('Operational journal write unconfirmed')
    return True


def merge(events, repairs):
    packet = exchange({'op': 'report', 'repairs': [
        {'code': row[0], 'after': row[2].timestamp()} for row in repairs]})
    remote = packet['events']
    totals = packet['totals']
    if len(totals) != len(repairs):
        raise ValueError('Incomplete repair evidence')
    combined = {}
    for event in events + remote:
        combined[event['id']] = event
    counts = {}
    sample = []
    for event in sorted(combined.values(), key=lambda e: (e['_received'], e['id']), reverse=True):
        stage = event['stage']
        counts[stage] = counts.get(stage, 0) + 1
        if counts[stage] <= 20:
            sample.append(event)
    merged = []
    for row, extra in zip(repairs, totals):
        code, kind, at, good, bad, last, first, recurrences = row
        firsts = [t for t in (first, extra['first']) if t is not None]
        lasts = [t for t in (last, extra['last']) if t is not None]
        merged.append((code, kind, at, good + extra['good'], bad + extra['bad'],
                       max(lasts, default=None), min(firsts, default=None), recurrences))
    return sample, merged
