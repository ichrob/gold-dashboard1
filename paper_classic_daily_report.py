"""Read-only coverage report for passive local classic simulation evidence."""
import sqlite3
from contextlib import closing
from pathlib import Path

SLOT_MS = 30_000
PROFILES = ('trend800nov', 'normal1000nov', 'ema3000nov', 'noema5000nov',
            'trend1000dec', 'normal1000dec', 'early1000dec', 'early5m1000nov')
CATEGORIES = ('no_signal', 'source_gap', 'product_gap', 'rule_block', 'entered', 'existing_position', 'other')


def summarize(path, start_ms, stop_ms, as_of_ms):
    """Use an explicit confirmed session window; absent evidence is not a decision.

    Report only completed 30-second slots. No ledger or cloud access, no
    inferred holiday/session, no historical replay, no fabricated source times.
    The caller must supply the confirmed session bounds and observation clock.
    """
    if any(type(x) is not int for x in (start_ms, stop_ms, as_of_ms)) or not 0 < start_ms < stop_ms or as_of_ms < start_ms or stop_ms - start_ms > 14*60*60*1000 or start_ms % SLOT_MS or stop_ms % SLOT_MS:
        raise ValueError('invalid session window')
    stop_slot = min(stop_ms, as_of_ms) // SLOT_MS
    first_slot = start_ms // SLOT_MS
    expected = stop_slot - first_slot
    report = dict(expectedCompletedSlots=expected, startAt=start_ms, throughAt=stop_slot*SLOT_MS,
                  evidenceAvailable=False, profiles={})
    for profile in PROFILES:
        report['profiles'][profile] = dict(storedWindows=None, unobservedWindows=None, categories=None, sourceUnverified=None)
    path = Path(path).resolve()
    if not path.is_file():
        return report
    with closing(sqlite3.connect(path.as_uri()+'?mode=ro', uri=True, timeout=0.25)) as db:
        db.execute('PRAGMA query_only=ON')
        if not db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='profile_cycles'").fetchone():
            return report
        rows = db.execute('SELECT profile, observation_slot, observation_at, category, source_verified FROM profile_cycles WHERE observation_slot>=? AND observation_slot<? ORDER BY profile, observation_slot', (first_slot, stop_slot))
        counts = {p: dict.fromkeys(CATEGORIES, 0) for p in PROFILES}
        unverified = dict.fromkeys(PROFILES, 0)
        seen = set()
        for profile, slot, observed, category, verified in rows:
            if profile not in counts or category not in CATEGORIES or type(slot) is not int or type(observed) is not int or observed//SLOT_MS != slot or type(verified) is not int or verified not in (0,1) or (profile,slot) in seen:
                raise ValueError('invalid stored profile evidence')
            seen.add((profile,slot))
            counts[profile][category] += 1
            unverified[profile] += 1-verified
        report['evidenceAvailable'] = True
        for profile in PROFILES:
            total = sum(counts[profile].values())
            report['profiles'][profile] = dict(storedWindows=total, unobservedWindows=expected-total,
                categories=counts[profile], sourceUnverified=unverified[profile])
    return report

