"""Bound one real decision between observations of the selected D1 revisions."""
import time

from candle_reliability import FRAMES
from cloudflare_candle_publish import exchange, verified_rows

SERIES = tuple('biquote/' + frame for frame in FRAMES) + ('xaus/1h',)


def observe_heads(token):
    heads = {key: exchange(key, token, 'HEAD') for key in SERIES}
    if not all(heads.values()):
        raise ValueError('Missing external candle head')
    return {'readCompletedAt': time.time() * 1000, 'heads': heads}


def decision_windows(before, decision_at, token):
    """A monotonic head revision detects even a change followed by a reversion."""
    if not 0 < before['readCompletedAt'] < decision_at <= time.time() * 1000:
        raise ValueError('Decision outside observation interval')
    # Cheaply reject a changed window before requesting any full snapshots.
    after = observe_heads(token)
    if after['readCompletedAt'] < decision_at or before['heads'] != after['heads']:
        raise ValueError('External window advanced')
    windows = {}
    for key in SERIES:
        snapshot = exchange(key, token, 'GET')
        head = snapshot['head']
        identity = {field: head[field] for field in ('revision', 'digest')}
        if identity != before['heads'][key]:
            raise ValueError('External window advanced during readback')
        verified_rows(key, snapshot)
        # Preserve each independent D1 payload's original number representation.
        windows[key] = snapshot
    return {'before': before, 'after': after, 'windows': windows}
