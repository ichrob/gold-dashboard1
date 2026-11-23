"""Bounded, forward-only EMA three-arm close pairing from existing paper events.

No market access, price inference, broker fills, additional SQL or trading policy.
Only observed closed original-spot proxy model exits may enter a paired cohort.
"""
import copy
import hashlib
import json
import math

VERSION = "ema-original-paired-forward-v1"
ARMS = ("ema_fixedpct1000", "ema_fixedatr1000", "ema_adaptiveatr1000")
MIN_PAIRED_FOR_REVIEW = 30
MAX_PENDING_GROUPS = 64
MAX_RECENT_PAIRS = 12
EXIT_REASONS = frozenset((
    "stop-observed", "target-observed", "session-end-observed",
    "time-limit-observed", "no-progress-observed",
))


def finite(value):
    return type(value) in (int, float) and math.isfinite(value)


def count(value):
    return value if type(value) is int and 0 <= value <= 1000000 else None


def _closed(account):
    if not isinstance(account, dict):
        return None
    current = count(account.get("exits"))
    archived = count(account.get("archivedExits", 0))
    return current + archived if current is not None and archived is not None else None


def _new(now):
    return dict(version=VERSION, startedAt=now, lastAt=now,
                pairedClosed=0, pairedModelNetEur={a: 0.0 for a in ARMS},
                validatedClosures={a: 0 for a in ARMS},
                excludedUnverified={a: 0 for a in ARMS},
                mismatchedCompleteGroups=0, evictedPartialGroups=0,
                pending=[], recentPairs=[],
                winningPolicyApproved=False, brokerNetVerified=False)


def _event(account, now):
    if not isinstance(account, dict) or account.get("priorEpochs", 0) != 0:
        return None
    if account.get("inconclusive", 0) != 0:
        return None
    events = account.get("recent")
    if not isinstance(events, list) or not events:
        return None
    e = events[-1]
    if not isinstance(e, dict):
        return None
    required = ("entryAt", "exitAt", "entrySourceAt", "exitSourceAt",
                "modelNetEur", "assumedRoundtripCostEur")
    if not all(finite(e.get(k)) for k in required):
        return None
    if (e["entryAt"] <= 0 or e["exitAt"] != now
            or e["entrySourceAt"] <= 0
            or not e["entrySourceAt"] <= e["entryAt"] <= now
            or not e["entrySourceAt"] < e["exitSourceAt"] <= e["exitAt"]
            or e["assumedRoundtripCostEur"] < 0
            or not isinstance(e.get("signalKey"), str)
            or not 0 < len(e["signalKey"]) <= 256
            or e.get("signalKind") not in
                ("original-1m-follow-through", "original-5m-follow-through")
            or e.get("direction") not in ("LONG", "SHORT")
            or e.get("exitReason") not in EXIT_REASONS
            or e.get("spotProxyOnly") is not True
            or e.get("productProfitVerified") is not False
            or e.get("brokerFillVerified") is not False):
        return None
    started = account.get("startedAt")
    if not finite(started) or e["entrySourceAt"] <= started:
        return None
    opaque = hashlib.sha256(json.dumps(
        [e["signalKey"], e["entrySourceAt"]], separators=(",", ":")
    ).encode()).hexdigest()[:32]
    return dict(group=opaque, entryAt=e["entryAt"],
                exitAt=e["exitAt"], entrySourceAt=e["entrySourceAt"],
                exitSourceAt=e["exitSourceAt"], direction=e["direction"],
                signalKind=e["signalKind"],
                net=round(e["modelNetEur"], 4),
                cost=round(e["assumedRoundtripCostEur"], 4))


def advance(before, after, now):
    """Observe only newly closed cases since the last acknowledged model tick.

    First call initializes prospective state; it NEVER reconstructs a prior
    closed case from a retained last-eight exit list.
    """
    if not isinstance(after, dict) or not finite(now) or now <= 0:
        return after
    cohort = after.get("emaPairedForward")
    if not isinstance(cohort, dict) or cohort.get("version") != VERSION:
        # A pure transition may rebuild its modeled state without carrying
        # optional diagnostics. Recover ONLY the previous audit baseline.
        # Neither source is allowed to manufacture earlier finished trades.
        prior = ((before or {}).get("emaPairedForward")
                 if isinstance(before, dict) else None)
        if isinstance(prior, dict) and prior.get("version") == VERSION:
            cohort = prior
        else:
            after["emaPairedForward"] = _new(now)
            return after
    if not finite(cohort.get("lastAt")) or now <= cohort["lastAt"]:
        if "emaPairedForward" not in after:
            after["emaPairedForward"] = copy.deepcopy(cohort)
        return after
    result = copy.deepcopy(cohort)
    result["lastAt"] = now
    old = (before or {}).get("accounts", {}) if isinstance(before, dict) else {}
    accounts = after.get("accounts", {})
    if not isinstance(old, dict) or not isinstance(accounts, dict):
        after["emaPairedForward"] = result
        return after
    pending = result["pending"]
    for arm in ARMS:
        earlier = _closed(old.get(arm))
        latest = _closed(accounts.get(arm))
        if earlier is None or latest is None or latest <= earlier:
            continue
        # More than one close is not a single timestamp-proven event.
        record = (_event(accounts.get(arm), now)
                  if latest - earlier == 1 else None)
        if record is None:
            result["excludedUnverified"][arm] += latest - earlier
            continue
        result["validatedClosures"][arm] += 1
        group = next((g for g in pending if g["id"] == record["group"]), None)
        if group is None:
            group = dict(id=record["group"], firstAt=now, arms={})
            pending.append(group)
        if arm in group["arms"]:
            result["excludedUnverified"][arm] += 1
            continue
        group["arms"][arm] = {k:v for k,v in record.items() if k != "group"}
        if len(group["arms"]) != len(ARMS):
            continue
        entries = [group["arms"][name] for name in ARMS]
        paired = all(
            all(row[key] == entries[0][key] for key in
                ("direction", "signalKind", "entryAt", "exitAt",
                 "entrySourceAt", "exitSourceAt"))
            for row in entries[1:])
        if paired:
            result["pairedClosed"] += 1
            for name in ARMS:
                result["pairedModelNetEur"][name] = round(
                    result["pairedModelNetEur"][name] +
                    group["arms"][name]["net"], 4)
            result["recentPairs"] = (
                result["recentPairs"] + [
                    dict(closedAt=now, costAssumedNetModelEur={
                        name:group["arms"][name]["net"] for name in ARMS})
                ])[-MAX_RECENT_PAIRS:]
        else:
            result["mismatchedCompleteGroups"] += 1
        pending.remove(group)
    # The bounded set cannot grow unbounded when a strict EMA policy refuses
    # entry. Eviction means an UNPAIRED unknown, never zero P/L.
    while len(pending) > MAX_PENDING_GROUPS:
        pending.pop(0)
        result["evictedPartialGroups"] += 1
    after["emaPairedForward"] = result
    return after


def report(state):
    source = state.get("emaPairedForward") if isinstance(state, dict) else None
    base = dict(status="not-yet-observed", readOnly=True, realOrders=False,
                historicalCoverageComplete=False, brokerNetVerified=False,
                strategyWinnerConfirmed=False, automaticPolicyChanges=False,
                allOriginalEntriesAndExitsPaired=False,
                requiredPairedCases=MIN_PAIRED_FOR_REVIEW,
                scope="prospective-shared-original-signal-and-exit-evidence")
    if not isinstance(source, dict) or source.get("version") != VERSION:
        return base
    n = count(source.get("pairedClosed"))
    sums = source.get("pairedModelNetEur")
    valid = source.get("validatedClosures")
    invalid = source.get("excludedUnverified")
    if (n is None or not all(isinstance(x, dict) for x in (sums,valid,invalid))
            or any(not finite(sums.get(k)) or count(valid.get(k)) is None
                   or count(invalid.get(k)) is None
                   or n > valid[k] for k in ARMS)):
        return dict(base, status="unavailable-invalid-stored-summary")
    pending = source.get("pending")
    if not isinstance(pending, list) or len(pending)>MAX_PENDING_GROUPS:
        return dict(base, status="unavailable-invalid-stored-summary")
    mismatched = count(source.get("mismatchedCompleteGroups"))
    evicted = count(source.get("evictedPartialGroups"))
    if mismatched is None or evicted is None:
        return dict(base, status="unavailable-invalid-stored-summary")
    accounts = state.get("accounts") or {}
    common = all(isinstance(accounts.get(k), dict) for k in ARMS)
    starts = [accounts[k].get("startedAt") for k in ARMS] if common else []
    common_start = (len(starts) == 3 and all(finite(v) and v>0 for v in starts)
                    and len(set(starts)) == 1)
    clean_epochs = common and all(
        accounts[k].get("priorEpochs", 0) == 0 and
        accounts[k].get("inconclusive", 0) == 0 for k in ARMS)
    enough = n >= MIN_PAIRED_FOR_REVIEW
    complete = common_start and clean_epochs and enough
    return dict(base, status=("review-required" if complete
                              else "collecting-incomplete"),
                checkedAt=source.get("lastAt"), startedAt=source.get("startedAt"),
                sameInitialStart=common_start, noUnknownEpochs=bool(clean_epochs),
                pairedClosedCases=n, pendingUnpairedGroups=len(pending),
                mismatchedCompleteGroups=mismatched,
                evictedPartialGroups=evicted,
                validatedClosures={k:valid[k] for k in ARMS},
                excludedUnverified={k:invalid[k] for k in ARMS},
                pairedModelNetAfterAssumedCostsEur={
                    k:round(sums[k], 4) for k in ARMS},
                differenceVs1p5AtrEur={
                    k:round(sums[k]-sums["ema_fixedatr1000"],4)
                    for k in ARMS},
                retainedRecentPairedCount=min(len(source.get("recentPairs") or []),
                                              MAX_RECENT_PAIRS),
                enoughCasesForManualReview=complete,
                note=("Strict same original signal, entry and exit source "
                      "timestamps. Only post-instrumentation cases. "
                      "Unpaired or unknown outcomes do not count as zero. "
                      "No confirmed profitable strategy or executable "
                      "KO product returns."))
