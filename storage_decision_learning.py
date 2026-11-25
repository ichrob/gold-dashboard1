"""Bounded daily decision evidence, not independent replay or broker returns.

Select one frozen background observation per Zurich trading hour BEFORE
looking at its forward outcomes. Persist only small aggregates in the existing
knowledge snapshot. Missing prices or outcomes never count as wins.
"""
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo
import math

HORIZONS = (15, 60, 240)
DIRECTIONS = ("LONG", "SHORT", "NEUTRAL")
LABELS = ("favorable", "unfavorable", "flat", "neutral", "missing")
ZONE = ZoneInfo("Europe/Zurich")
MAX_HOURS = 14
RULE = "intraday-trend-follow-v7"
SCOPE = "first-recorded-background-case-per-zurich-hour-two-day-lag"
_SQL = """WITH hours AS (
    SELECT generate_series(%s::timestamptz, %s::timestamptz,
                           interval '1 hour') AS hour_at
), chosen AS MATERIALIZED (
    SELECT h.hour_at, a.id, a.payload
    FROM hours h
    CROSS JOIN LATERAL (
        SELECT id,payload FROM bob_decision_audit
        WHERE recorded_at >= h.hour_at
          AND recorded_at < h.hour_at + interval '1 hour'
          AND payload->>'origin'='background'
        ORDER BY recorded_at,id LIMIT 1
    ) a
)
SELECT c.hour_at, c.payload->'recordedAt', c.payload->'price',
       c.payload->'marketEvaluable', c.payload->>'ruleVersion',
       c.payload->>'direction', c.payload->>'shadowDirection',
       o15.truth, o60.truth, o240.truth
FROM chosen c
LEFT JOIN bob_decision_outcomes o15 ON o15.decision_id=c.id AND o15.horizon=15
LEFT JOIN bob_decision_outcomes o60 ON o60.decision_id=c.id AND o60.horizon=60
LEFT JOIN bob_decision_outcomes o240 ON o240.decision_id=c.id AND o240.horizon=240
ORDER BY c.hour_at LIMIT 15"""


def _window(slot):
    # UTC storage slot determines the same historical Zurich day for all
    # half-hour updates of that snapshot, including DST transitions.
    day = datetime.fromtimestamp(slot, timezone.utc).astimezone(ZONE).date() - timedelta(days=2)
    start = datetime(day.year, day.month, day.day, 8, tzinfo=ZONE)
    return day, start, start + timedelta(hours=MAX_HOURS)


def _num(value):
    return type(value) in (int, float) and math.isfinite(value)


def _empty():
    return {name: 0 for name in LABELS}


def _label(score, direction):
    if score is None:
        return "missing"
    if direction == "NEUTRAL":
        return "neutral"
    return "favorable" if score > 0 else "unfavorable" if score < 0 else "flat"


def suggestions(groups, comparable_hours):
    """Review prompts only, never automatically change a rule or delete data."""
    if comparable_hours == 0:
        return ["collect-current-rule-evidence"]
    item = groups["60"]
    flags = []
    if item["active"]["missing"] or item["shadow"]["missing"]:
        flags.append("investigate-missing-followup-evidence")
    if item["neutralShadowFavorable"] or item["neutralShadowUnfavorable"]:
        flags.append("compare-neutral-filter-with-shadow-on-independent-holdout")
    if item["activeBetter"] != item["shadowBetter"]:
        flags.append("repeat-paired-direction-comparison-across-days-and-costs")
    return flags or ["continue-collecting-independent-comparisons"]


def summarize(rows, slot):
    from decision_audit import outcome, milliseconds
    day, start, end = _window(slot)
    if not isinstance(rows, list) or len(rows) > MAX_HOURS:
        raise ValueError("Unbounded daily decision sample")
    groups = {str(h): {"active": _empty(), "shadow": _empty(),
                       "paired": 0, "shadowBetter": 0, "activeBetter": 0,
                       "equal": 0, "neutralShadowFavorable": 0,
                       "neutralShadowUnfavorable": 0} for h in HORIZONS}
    seen = set()
    other_rule = 0
    for row in rows:
        if not isinstance(row, (tuple, list)) or len(row) != 10:
            raise ValueError("Invalid decision sample")
        hour, at, price, valid, version, direction, shadow, *truths = row
        if (not isinstance(hour, datetime) or hour.tzinfo is None
                or not start <= hour < end or hour in seen
                or hour.minute or hour.second or hour.microsecond):
            raise ValueError("Invalid or duplicate hourly case")
        seen.add(hour)
        if version != RULE:
            other_rule += 1
            continue
        clock_ok = (_num(at) and hour.timestamp()*1000 <= at <
                    (hour.timestamp()+3600)*1000)
        record = {"recordedAt": at, "price": price, "direction": direction,
                  "shadowDirection": shadow, "marketEvaluable": valid is True}
        for horizon, truth in zip(HORIZONS, truths):
            group = groups[str(horizon)]
            result = None
            if (clock_ok and valid is True and _num(price) and price > 0
                    and direction in DIRECTIONS and isinstance(truth, dict)
                    and _num(truth.get("price")) and truth["price"] > 0
                    and milliseconds(truth.get("at")) is not None):
                result = outcome(record, truth, horizon)
            # Neutral has a valid zero-exposure reference only if a valid
            # forward outcome exists. Unknown shadow is always missing.
            a = (0 if direction == "NEUTRAL" else result.get("directionalPct")) if result else None
            b = (0 if shadow == "NEUTRAL" else result.get("shadowPct")) if result and shadow in DIRECTIONS else None
            if not _num(a): a = None
            if not _num(b): b = None
            group["active"][_label(a, direction)] += 1
            group["shadow"][_label(b, shadow)] += 1
            if a is not None and b is not None:
                group["paired"] += 1
                if direction == "NEUTRAL" and shadow in ("LONG", "SHORT"):
                    if b > 0: group["neutralShadowFavorable"] += 1
                    elif b < 0: group["neutralShadowUnfavorable"] += 1
                group["shadowBetter" if b > a else "activeBetter" if a > b else "equal"] += 1
    return {"status": "observed" if rows else "not-observed",
            "reviewSuggestions": suggestions(groups, len(seen)-other_rule),
            "day": day.isoformat(), "ruleVersion": RULE, "scope": SCOPE,
            "expectedHours": MAX_HOURS, "observedHours": len(seen),
            "otherRuleHours": other_rule, "horizons": groups,
            "independentReplayVerified": False, "netProfitVerified": False,
            "deletionAuthorized": False}


def capture(conn, slot):
    """No additional worker; use a nested, strictly bounded savepoint."""
    _, start, end = _window(slot)
    try:
        # Discard SELECT-local settings even inside a caller-owned transaction.
        with conn.transaction(force_rollback=True):
            conn.execute("SET LOCAL statement_timeout='800ms'")
            conn.execute("SET LOCAL lock_timeout='200ms'")
            rows = conn.execute(_SQL, (start, end-timedelta(hours=1))).fetchall()
            return summarize(rows, slot)
    except Exception:
        return {"status": "not-observed"}


def project(value):
    unavailable = {"status": "not-observed"}
    if not isinstance(value, dict) or value.get("status") != "observed":
        return unavailable
    try:
        day = value["day"]
        if (datetime.strptime(day, "%Y-%m-%d").date().isoformat() != day
                or value["ruleVersion"] != RULE):
            return unavailable
        observed, other = value["observedHours"], value["otherRuleHours"]
        if (type(observed) is not int or not 1 <= observed <= MAX_HOURS
                or type(other) is not int or not 0 <= other <= observed):
            return unavailable
        groups = {}
        for horizon in HORIZONS:
            item = value["horizons"][str(horizon)]
            group = {}
            for side in ("active", "shadow"):
                counts = item[side]
                if (type(counts) is not dict or set(counts) != set(LABELS)
                        or any(type(v) is not int or not 0 <= v <= MAX_HOURS
                               for v in counts.values())
                        or sum(counts.values()) != observed-other):
                    return unavailable
                group[side] = {k: counts[k] for k in LABELS}
            for label in ("paired", "shadowBetter", "activeBetter", "equal",
                          "neutralShadowFavorable", "neutralShadowUnfavorable"):
                n = item[label]
                if type(n) is not int or not 0 <= n <= observed-other:
                    return unavailable
                group[label] = n
            if (group["paired"] != group["shadowBetter"] + group["activeBetter"] + group["equal"]
                    or group["paired"] > observed-other-max(group["active"]["missing"],group["shadow"]["missing"])
                    or group["neutralShadowFavorable"] > min(group["active"]["neutral"], group["shadow"]["favorable"], group["shadowBetter"])
                    or group["neutralShadowUnfavorable"] > min(group["active"]["neutral"], group["shadow"]["unfavorable"], group["activeBetter"])
                    or group["neutralShadowFavorable"]+group["neutralShadowUnfavorable"] > group["active"]["neutral"]):
                return unavailable
            groups[str(horizon)] = group
        return {"status": "observed", "day": day, "ruleVersion": RULE,
                "scope": SCOPE, "expectedHours": MAX_HOURS, "observedHours": observed,
                "otherRuleHours": other, "horizons": groups,
                "reviewSuggestions": suggestions(groups, observed-other),
                "independentReplayVerified": False, "netProfitVerified": False,
                "deletionAuthorized": False}
    except (KeyError, TypeError, ValueError, OverflowError):
        return unavailable
