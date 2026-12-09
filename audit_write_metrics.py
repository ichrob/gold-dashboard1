"""Process-local counts of completed audit SQL statements, before outer commit.

The first payload rewrite per interval is sampled. Only fixed categories leave
the process. The existing audit call drives reporting, without a timer or SQL.
"""
import threading
import time

_GROUPS = {
    'quotes': ('quoteSourceAt','dataQuoteSource','sourceObservations','oneSidedQuote','marketCrossCheck'),
    'leverage': ('leverageObservation','issuerLeverageObservation','leverageReference','leverageSourceAt'),
    'recovery': ('sourceRecovery','fieldRecovery','thirdSourceEvidence','repairLearning'),
    'source_status': ('sourceStatusEvidence','snapshotId','timeEvidence'),
    'audit_state': ('state','missing','missingChecks','consecutiveChecks','firstSeenAt','needsKiHelp','missingSince'),
    'venue': ('brokerVenueEvidence','brokerVenueStatus','executionResearch'),
}
_KNOWN = frozenset(k for keys in _GROUPS.values() for k in keys)
_lock = threading.Lock()
_start = None
_counts = [0, 0]
_sample = None
_ABSENT = object()


def categories(before, after):
    if not isinstance(before, dict):
        return ('initial',)
    groups = set()
    def differs(a, b, keys):
        return any(a.get(k, _ABSENT) != b.get(k, _ABSENT) for k in keys)
    if differs(before, after, (before.keys() | after.keys()) - {'items'}):
        groups.add('report')
    left, right = before.get('items', []), after.get('items', [])
    if len(left) != len(right) or any(a.get('isin') != b.get('isin') for a,b in zip(left,right)):
        groups.add('membership')
    else:
        for a,b in zip(left,right):
            if a == b:
                continue
            groups.update(group for group, keys in _GROUPS.items() if differs(a,b,keys))
            if differs(a,b,(a.keys() | b.keys()) - _KNOWN):
                groups.add('other')
    return tuple(sorted(groups or {'unclassified'}))


def observe(clock_only, before, after, *, binding_changed=False):
    global _start, _sample
    try:
        with _lock:
            now = time.monotonic()
            if _start is None:
                _start = now
            _counts[0 if clock_only else 1] += 1
            if not clock_only and _sample is None:
                _sample = ('binding_changed',) if binding_changed else categories(before, after)
            if now - _start < 900:
                return
            line = (f'BOB_AUDIT_WRITE window_s={int(now-_start)} clock_sql={_counts[0]} '
                    f'payload_sql={_counts[1]} first_payload_groups={",".join(_sample or ("none",))}')
            _counts[:] = [0, 0]
            _start, _sample = now, None
        print(line, flush=True)
    except Exception:
        # Best-effort telemetry must never roll back a product audit.
        return
