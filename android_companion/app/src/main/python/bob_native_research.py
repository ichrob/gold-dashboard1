"""Compute the daily report from closed, externally archived BiQuote revisions."""
import hashlib
import json
from datetime import datetime, timezone
from time import monotonic

import gold_intraday_research as lab
import gold_research_center as center
import gold_research_offline_core as core

SOURCE = "biquote · XAU/USD Broker/MT5"
MINUTE = 60_000


def _page_groups(page, first, before, cutoff, now):
    if (page["firstOpenTime"] != first or page["lastOpenTime"] != before - MINUTE
            or page["nextBeforeOpenTime"] != first or page["key"] != "biquote/1m"):
        raise ValueError("archive interval mismatch")
    rows = page["archiveRevisions"]
    if not isinstance(rows, list) or len(rows) > 512:
        raise ValueError("archive revision bound")
    # D1 observations which have no matching archived original invalidate this
    # history window. Never silently compute on an older version of a candle.
    archived = {(r["open_time"], center.canonical(r["payload"])) for r in rows}
    live = page["d1Revisions"]
    if not isinstance(live, list) or len(live) > 512:
        raise ValueError("live revision bound")
    for revision in live:
        clock, raw = revision["open_time"], revision["payload"]
        seen = revision.get("d1_first_seen_ms")
        if (type(clock) is not int or not first <= clock < before or clock % MINUTE
                or type(seen) is not int or not 0 < seen <= cutoff * 1000
                or not isinstance(raw, str)
                or hashlib.sha256(raw.encode()).hexdigest() != revision.get("digest")):
            raise ValueError("invalid live revision")
        if (clock, center.canonical(json.loads(raw))) not in archived:
            raise ValueError("external original coverage incomplete")
    identities = set()
    by_clock = {}
    for row in rows:
        clock, fingerprint, bar = row["open_time"], row["fingerprint"], row["payload"]
        if (type(clock) is not int or not first <= clock < before or clock % MINUTE
                or row["source_key"] != "biquote/1m" or bar["openTime"] != clock
                or bar["source"] != SOURCE or bar.get("isOpen") is not False
                or bar.get("providerIsOpen") is not False or bar.get("estimated")
                or len(fingerprint) != 64 or any(c not in "0123456789abcdef" for c in fingerprint)
                or (clock, fingerprint) in identities
                or datetime.fromisoformat(row["recorded_at"]).astimezone(timezone.utc) > now):
            raise ValueError("invalid archived original")
        identities.add((clock, fingerprint))
        count, _ = by_clock.get(clock, (0, None))
        by_clock[clock] = (count + 1, None if count else bar)
    return by_clock


def _window(bridge, cutoff, now):
    # Pages are disjoint and fetched newest first. Count all revisions towards
    # the clipping limit, even when an ambiguous minute emits no candle.
    before = cutoff * 1000 // MINUTE * MINUTE
    end = before
    remaining = core.MAX_INPUT_BARS
    bars = []
    ambiguous = 0
    newest = None
    for _ in range(160):
        first = before - 128 * MINUTE
        groups = _page_groups(json.loads(str(bridge.page(before))), first, before, cutoff, now)
        for clock in sorted(groups, reverse=True):
            if newest is None:
                newest = clock
            count, bar = groups[clock]
            if count > remaining:
                if end - newest > 5 * MINUTE:
                    raise ValueError("stale archive")
                bars.reverse()
                return bars, ambiguous
            remaining -= count
            if count == 1:
                bars.append(bar)
            else:
                ambiguous += 1
        del groups
        before = first
    raise ValueError("full archive window unavailable")


def run(bridge, cutoff, previous):
    now = datetime.fromtimestamp(cutoff, timezone.utc)
    bars, ambiguous = _window(bridge, cutoff, now)
    bridge.checkResources()
    started = monotonic()
    with lab.share_handset_inputs(bars):
        report = core.compute(bars, json.loads(previous), now=now)
    elapsed = monotonic() - started
    bridge.checkResources()
    if elapsed > 30:
        raise ValueError("calculation budget exceeded")
    report["archiveEvidence"] = dict(sourceKey="biquote/1m", archiveAsOf=now.isoformat(),
        rowLimit=core.MAX_INPUT_BARS, clipped=True, ambiguousClocks=ambiguous,
        historicalAvailabilityVerified=False, referenceKind="broker_XAU_USD_not_verified_spot")
    report["operatingSample"] = dict(calculationSeconds=round(elapsed, 3), executor="samsung",
        runtime="bob-handy", sustainedHeadroomVerified=False)
    body = center.canonical(report)
    if len(body) > center.MAX_REPORT_BYTES:
        raise ValueError("oversize report")
    return body.decode()
