"""Compare saved decision-learning snapshots, never raw evidence or live rules.

Two disjoint seven-calendar-day Zurich windows, with explicit missing trading
days. Descriptive counts only; neither causality nor actual net profit is
established by a change in historical direction accuracy.
"""
from datetime import datetime, timedelta, timezone
import hashlib
import os
import time
from storage_decision_learning import project as daily_project, _window, RULE, HORIZONS, LABELS, MAX_HOURS

DAY = 86400
SCOPE = "two-seven-day-windows-saved-hourly-decision-samples"
PAIR_KEYS = ("paired", "activeBetter", "shadowBetter", "equal",
             "neutralShadowFavorable", "neutralShadowUnfavorable")


def _empty():
    return {"scheduledWeekdays": 0, "observedWeekdays": 0,
            "observedHours": 0, "otherRuleHours": 0,
            "horizons": {str(h): {"active": {k: 0 for k in LABELS},
                                 "shadow": {k: 0 for k in LABELS},
                                 **{k: 0 for k in PAIR_KEYS}} for h in HORIZONS}}


def _rate(counts):
    # Flat directional outcomes remain in denominator; neutral and missing
    # are never silently classified as a correct or incorrect directional call.
    n = sum(counts[k] for k in ("favorable", "unfavorable", "flat"))
    return round(100 * counts["favorable"] / n, 2) if n else None


def _finish(window):
    window["missingWeekdays"] = window["scheduledWeekdays"] - window["observedWeekdays"]
    window["expectedHours"] = window["scheduledWeekdays"] * MAX_HOURS
    window["missingHours"] = window["expectedHours"] - window["observedHours"]
    for group in window["horizons"].values():
        group["activeHitRatePct"] = _rate(group["active"])
        group["shadowHitRatePct"] = _rate(group["shadow"])
    return window


def summarize(rows, end_slot):
    """end_slot is the current UTC day boundary, excluded from this report."""
    if type(end_slot) is not int or end_slot % DAY or end_slot < 14*DAY:
        raise ValueError("Invalid snapshot cutoff")
    if not isinstance(rows, list) or len(rows) > 14:
        raise ValueError("Unbounded saved decision window")
    saved = {}
    for slot, value in rows:
        if (type(slot) is not int or slot % DAY or slot in saved
                or not end_slot-14*DAY <= slot < end_slot):
            raise ValueError("Invalid or repeated snapshot slot")
        saved[slot] = daily_project(value)
    windows = []
    for first in (end_slot-14*DAY, end_slot-7*DAY):
        window = _empty()
        window["startDay"] = _window(first)[0].isoformat()
        window["endDayExclusive"] = (_window(first+6*DAY)[0]+timedelta(days=1)).isoformat()
        for slot in range(first, first+7*DAY, DAY):
            day = _window(slot)[0]
            # Weekends are outside the configured regular trading schedule.
            # A missing weekday can include a holiday; not evidence of outage.
            if day.weekday() >= 5:
                continue
            window["scheduledWeekdays"] += 1
            item = saved.get(slot, {})
            if item.get("status") != "observed" or item.get("day") != day.isoformat():
                continue
            window["observedWeekdays"] += 1
            window["observedHours"] += item["observedHours"]
            window["otherRuleHours"] += item["otherRuleHours"]
            for h, group in item["horizons"].items():
                target = window["horizons"][h]
                for side in ("active", "shadow"):
                    for key in LABELS:
                        target[side][key] += group[side][key]
                for key in PAIR_KEYS:
                    target[key] += group[key]
        windows.append(_finish(window))
    previous, recent = windows
    return {"status": "observed" if any(w["observedWeekdays"] for w in windows) else "not-observed",
            "scope": SCOPE, "ruleVersion": RULE, "endSlotExclusive": end_slot,
            "previous": previous, "recent": recent,
            "independentReplayVerified": False, "improvementVerified": False,
            "netProfitVerified": False, "deletionAuthorized": False}


def report(conn, now=None):
    now = datetime.now(timezone.utc) if now is None else now
    if not isinstance(now, datetime) or now.tzinfo is None:
        return {"status": "not-observed"}
    end_slot = int(now.timestamp() // DAY) * DAY
    import external_history_result
    if external_history_result.enabled():
        result = external_history_result.current().get('weekly') or {}
        if result.get('endSlotExclusive') == end_slot and project(result).get('status') == 'observed':
            return result
        return {'status': 'not-observed'}
    # Closed slots are immutable in the daily capture loop. A new UTC day
    # gets a new key. Only the first reader needs the 14 seed projections.
    external = bool(os.getenv('BOB_SOURCE_D1_TOKEN'))
    key = hashlib.sha256(f'weekly-decisions-v1/{end_slot}'.encode()).hexdigest()
    if external:
        from status_views import rpc
        try:
            packet = rpc({'op':'read','views':[{'name':'storage-health','key':key,'since':end_slot}]})
            cached = packet.get('storage-health', {}).get('report', {})
            if (cached.get('endSlotExclusive') == end_slot and cached.get('calculationProvider') == 'cloudflare'
                    and project(cached)['status'] == 'observed'):
                return dict(cached, resultReadFrom='turso')
        except (KeyError, TypeError, ValueError, OSError):
            pass
    try:
        with conn.transaction(force_rollback=True):
            conn.execute("SET LOCAL statement_timeout='500ms'")
            conn.execute("SET LOCAL lock_timeout='200ms'")
            rows = conn.execute("""SELECT slot,summary->'decisionOutcomeSample'
                FROM bob_knowledge_snapshots
                WHERE area='decisions' AND slot >= %s AND slot < %s
                ORDER BY slot LIMIT 15""", (end_slot-14*DAY, end_slot)).fetchall()
        baseline = summarize(rows, end_slot)
        if external and baseline['status'] == 'observed':
            try:
                clean = [(slot,daily_project(item)) for slot,item in rows]
                result = rpc({'op':'weekly-compute','end':end_slot,'rows':clean})
                if result == baseline:
                    result['calculationProvider'] = 'cloudflare'
                    rpc({'op':'save','name':'storage-health','key':key,'at':time.time(),'report':result})
                    return result
            except (KeyError, TypeError, ValueError, OSError):
                pass
        return baseline
    except Exception:
        return {"status": "not-observed"}


def project(value):
    """Compact private readout of the 60-minute comparison only."""
    missing = {"status": "not-observed"}
    if not isinstance(value, dict) or value.get("status") != "observed":
        return missing
    try:
        end = value["endSlotExclusive"]
        if type(end) is not int or end % DAY or end < 14*DAY:
            return missing
        out = {}
        for name, first in (("previous", end-14*DAY), ("recent", end-7*DAY)):
            row = value[name]
            dates = (_window(first)[0].isoformat(),
                     (_window(first+6*DAY)[0]+timedelta(days=1)).isoformat())
            if (row["startDay"], row["endDayExclusive"]) != dates:
                return missing
            nums = {k: row[k] for k in ("scheduledWeekdays", "observedWeekdays",
                                       "observedHours", "otherRuleHours")}
            if (any(type(n) is not int or not 0 <= n <= 98 for n in nums.values())
                    or nums["scheduledWeekdays"] != 5
                    or nums["observedWeekdays"] > 5
                    or not nums["observedWeekdays"] <= nums["observedHours"] <= MAX_HOURS*nums["observedWeekdays"]
                    or nums["otherRuleHours"] > nums["observedHours"]):
                return missing
            item = row["horizons"]["60"]
            group = {}
            n = nums["observedHours"] - nums["otherRuleHours"]
            for side in ("active", "shadow"):
                counts = item[side]
                if (type(counts) is not dict or set(counts) != set(LABELS)
                        or any(type(v) is not int or not 0 <= v <= n for v in counts.values())
                        or sum(counts.values()) != n):
                    return missing
                group[side] = {k: counts[k] for k in LABELS}
            for key in PAIR_KEYS:
                count = item[key]
                if type(count) is not int or not 0 <= count <= n:
                    return missing
                group[key] = count
            if (group["paired"] != group["activeBetter"]+group["shadowBetter"]+group["equal"]
                    or group["paired"] > n-max(group["active"]["missing"],group["shadow"]["missing"])
                    or group["neutralShadowFavorable"] > min(group["active"]["neutral"],group["shadow"]["favorable"],group["shadowBetter"])
                    or group["neutralShadowUnfavorable"] > min(group["active"]["neutral"],group["shadow"]["unfavorable"],group["activeBetter"])
                    or group["neutralShadowFavorable"]+group["neutralShadowUnfavorable"] > group["active"]["neutral"]):
                return missing
            group["activeHitRatePct"] = _rate(group["active"])
            group["shadowHitRatePct"] = _rate(group["shadow"])
            out[name] = dict(nums, startDay=dates[0], endDayExclusive=dates[1],
                             missingWeekdays=5-nums["observedWeekdays"],
                             missingHours=5*MAX_HOURS-nums["observedHours"],
                             outcome60m=group)
        if not any(w["observedWeekdays"] for w in out.values()):
            return missing
        # Even two fully observed windows are descriptive, not causal.
        if value.get('calculationProvider') == 'cloudflare':
            out['calculationProvider'] = 'cloudflare'
            if value.get('resultReadFrom') == 'turso':
                out['resultReadFrom'] = 'turso'
        return dict(out, status="observed", scope=SCOPE, ruleVersion=RULE,
                    independentReplayVerified=False, improvementVerified=False,
                    netProfitVerified=False, deletionAuthorized=False)
    except (KeyError, TypeError, ValueError, OverflowError, OSError):
        return missing
