"""Bounded historical label consistency review, without rewriting evidence.

The original formula inputs are not recalculated here. Compare the original
aggregate label with the stored per-metric labels; archived/malformed data
remain unknown. Separate old and new classification semantics.
"""
from datetime import datetime, timedelta, timezone
from metric_quality import LABELS, STEPS, VERSION

PER_SCOPE = 8
SCOPES = tuple(f"{family}:{frame}" for family in ("display", "dmi") for frame in STEPS)
FAMILIES = ("display", "dmi")
BUCKETS = ("sampled", "storedMatched", "storedMatchedWithMissing",
           "storedMatchedWithMismatch", "consistentMatched", "unavailable",
           "mismatch", "archivedOrUnknown", "newClassification")
SCOPE = "bounded-historical-stored-metric-label-consistency-not-formula-replay"

# Each exact version/scope/bar interval uses the existing primary key.
# Choose rows by bar time before examining their labels or payload sizes.
_SQL = """SELECT selected.scope,selected.payload->>'status',selected.payload->'metrics',
    selected.payload->>'classificationVersion',
    (selected.payload ? '_bobColdMetricV1' OR selected.payload ? '_bobColdMetricV2'),
    selected.checked_at
    FROM unnest(%s::text[]) AS requested(scope)
    CROSS JOIN LATERAL (
        SELECT scope,payload,checked_at FROM bob_metric_checks
        WHERE version=%s AND scope=requested.scope AND bar_at >= %s AND bar_at < %s
        ORDER BY bar_at DESC LIMIT %s
    ) selected"""


def _bounds(slot):
    if type(slot) is not int or slot % 86400 or slot < 7*86400:
        raise ValueError("Invalid UTC snapshot slot")
    end = datetime.fromtimestamp(slot, timezone.utc).date()
    start = end - timedelta(days=7)
    return start.isoformat(), end.isoformat(), (slot-7*86400)*1000, slot*1000


def _empty():
    return {key: 0 for key in BUCKETS}


def _classify(metrics):
    if type(metrics) is not dict or not set(metrics) <= set(LABELS):
        return None
    if not metrics:
        return "unavailable"
    values = []
    for item in metrics.values():
        if type(item) is not dict or item.get("status") not in ("matched", "mismatch", "unavailable"):
            return None
        values.append(item["status"])
    if "mismatch" in values:
        return "mismatch"
    if "unavailable" in values:
        return "unavailable"
    return "matched"


def summarize(rows, slot):
    start, end, low, high = _bounds(slot)
    if not isinstance(rows, list) or len(rows) > len(SCOPES)*PER_SCOPE:
        raise ValueError("Unbounded historical quality sample")
    groups = {name: _empty() for name in FAMILIES}
    scope_counts = {name: 0 for name in SCOPES}
    for scope, stored, metrics, classification, archived, checked_at in rows:
        if scope not in SCOPES or type(archived) is not bool or type(checked_at) is not int:
            raise ValueError("Unexpected quality sample")
        scope_counts[scope] += 1
        if scope_counts[scope] > PER_SCOPE:
            raise ValueError("Unbounded scope")
        # A late capture is not evidence from the completed evaluation window.
        if not low <= checked_at < high:
            continue
        group = groups[scope.split(":")[0]]
        group["sampled"] += 1
        if classification == "metric-status-v2":
            group["newClassification"] += 1
        if stored == "matched" and not archived:
            group["storedMatched"] += 1
        effective = _classify(metrics) if not archived else None
        if effective == "matched" and stored == "matched":
            group["consistentMatched"] += 1
        elif effective == "unavailable":
            group["unavailable"] += 1
            if stored == "matched":
                group["storedMatchedWithMissing"] += 1
        elif effective == "mismatch":
            group["mismatch"] += 1
            if stored == "matched":
                group["storedMatchedWithMismatch"] += 1
        else:
            # Even valid individual matches without matching aggregate label
            # need further review; do not treat them as a verified match.
            group["archivedOrUnknown"] += 1
    return {"status": "observed" if any(g["sampled"] for g in groups.values()) else "not-observed",
            "startDay": start, "endDayExclusive": end, "scope": SCOPE,
            "families": groups, "sampleCap": len(SCOPES)*PER_SCOPE,
            "independentFormulaReplayVerified": False, "fullHistoryVerified": False,
            "deletionAuthorized": False}


def capture(conn, slot):
    try:
        _, _, low, high = _bounds(slot)
        with conn.transaction(force_rollback=True):
            conn.execute("SET LOCAL statement_timeout='500ms'")
            conn.execute("SET LOCAL lock_timeout='200ms'")
            rows = conn.execute(_SQL, (list(SCOPES), VERSION, low, high, PER_SCOPE)).fetchall()
        return summarize(rows, slot)
    except Exception:
        return {"status": "not-observed"}


def project(value):
    missing = {"status": "not-observed"}
    if not isinstance(value, dict) or value.get("status") != "observed":
        return missing
    try:
        start, end = value["startDay"], value["endDayExclusive"]
        cutoff = datetime.strptime(end, "%Y-%m-%d").replace(tzinfo=timezone.utc)
        expected_start, expected_end, _, _ = _bounds(int(cutoff.timestamp()))
        if (start, end) != (expected_start, expected_end):
            return missing
        groups = value["families"]
        if type(groups) is not dict or set(groups) != set(FAMILIES):
            return missing
        out = {}
        for name in FAMILIES:
            item = groups[name]
            if type(item) is not dict or set(item) != set(BUCKETS):
                return missing
            if any(type(n) is not int or not 0 <= n <= len(STEPS)*PER_SCOPE for n in item.values()):
                return missing
            n = item["sampled"]
            if (item["consistentMatched"]+item["unavailable"]+item["mismatch"]+item["archivedOrUnknown"] != n
                    or item["storedMatched"] > n or item["newClassification"] > n
                    or item["storedMatchedWithMissing"] > item["unavailable"]
                    or item["storedMatchedWithMismatch"] > item["mismatch"]
                    or item["consistentMatched"]+item["storedMatchedWithMissing"]+item["storedMatchedWithMismatch"] > item["storedMatched"]):
                return missing
            out[name] = {k: item[k] for k in BUCKETS}
        if not any(g["sampled"] for g in out.values()):
            return missing
        return {"status": "observed", "startDay": start, "endDayExclusive": end,
                "scope": SCOPE, "families": out, "sampleCap": len(SCOPES)*PER_SCOPE,
                "independentFormulaReplayVerified": False, "fullHistoryVerified": False,
                "deletionAuthorized": False}
    except (KeyError, TypeError, ValueError, OverflowError, OSError):
        return missing
