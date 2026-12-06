"""Prospective confirmed-direction shadow cases, isolated from every ledger.

A common spot observation is used for all active profile comparisons. Original
entry gates are evidence, never permission to trade. No synthetic broker fills.
"""
import copy
import json
import math
from datetime import datetime
from zoneinfo import ZoneInfo

import intraday_timing_study as timing

VERSION = "confirmed-scenario-shadow-v1"
MINUTE = 60000
GAP = 90000
MAX_ACTIVE = 124
RECENT = 20
LEVERAGE = 5.
COST_RATE = .006
FIXED_COST = 2.
RISK_FRACTION = .01


def number(v):
    return type(v) in (int, float) and math.isfinite(v)


def positive(v):
    return number(v) and v > 0


def session(now):
    t = datetime.fromtimestamp(now / 1000, ZoneInfo("Europe/Zurich"))
    return t.weekday() < 5 and (8, 0) <= (t.hour, t.minute) < (21, 45)


def seed(now):
    return dict(version=VERSION, startedAt=now, checkedAt=None, lastBars={},
                active=[], recent=[], profiles={}, scenarios=0,
                capacityRejected=0, realOrders=False)


def candidate(market, quote, now):
    if not isinstance(market, dict) or not quote.get("available"):
        return None
    side, bar = market.get("direction"), market.get("analysisBarAt")
    at, price = quote.get("at"), quote.get("price")
    if (market.get("ready") is not True or market.get("priceFresh") is not True
            or side not in ("LONG", "SHORT") or not number(bar)
            or not number(at) or not positive(price) or not 0 <= now-at <= MINUTE
            or market.get("dataAt") != at or market.get("price") != price
            or not 0 <= now-bar <= 20*MINUTE or not session(now)):
        return None
    return side, bar


def original_atr(bundle, now):
    rows, reason = timing.minute_history(bundle, now, modeled=False)
    if reason:
        return None, reason
    signal = timing.frame_signal(rows, 5, now)
    atr = signal.get("atr")
    return (atr, None) if positive(atr) else (None, "original-atr-unavailable")


def stats(state, name):
    return state["profiles"].setdefault(name, dict(scenarios=0, entries=0,
        closed=0, wins=0, losses=0, flat=0, inconclusive=0,
        netEur=0., maxObservedAdverseEur=0., blockedScenarios=0))


def finish(state, case, status, reason, price=None, at=None):
    case.update(status=status, exitReason=reason, exitPrice=price, exitSourceAt=at)
    sign = 1 if case["direction"] == "LONG" else -1
    for name, arm in case["arms"].items():
        a = stats(state, name)
        if arm["status"] in ("closed", "inconclusive"):
            continue
        if status != "closed" or arm["status"] != "open":
            arm.update(status="inconclusive", netEur=None)
            a["inconclusive"] += 1
            continue
        net = round(max(-arm["allocationEur"],
                        sign*(price-case["entrySpot"])/case["entrySpot"]
                        * LEVERAGE*arm["allocationEur"]-arm["costEur"]), 4)
        arm.update(status="closed", netEur=net)
        a["closed"] += 1
        a["wins"] += int(net > 0)
        a["losses"] += int(net < 0)
        a["flat"] += int(net == 0)
        a["netEur"] = round(a["netEur"] + net, 4)
    state["recent"] = (state["recent"] + [case])[-RECENT:]


def advance(old, bundle, market, now, profiles):
    return advance_owned(copy.deepcopy(old), bundle, market, now, profiles)


def advance_owned(s, bundle, market, now, profiles):
    """Advance a private, freshly decoded checkpoint in place."""
    if not number(now) or (s["checkedAt"] is not None and now <= s["checkedAt"]):
        return s
    s["checkedAt"] = now
    quote = timing.source(bundle, now, modeled=False)
    valid = quote.get("available") is True and quote.get("estimated") is not True
    price, at = quote.get("price"), quote.get("at")
    valid = valid and positive(price) and number(at) and 0 <= now-at <= MINUTE
    kept = []
    for case in s["active"]:
        if now-case["lastObservedAt"] > GAP or (valid and at-case["lastSourceAt"] > GAP):
            finish(s, case, "inconclusive", "observation-gap")
            continue
        if not valid or at <= case["lastSourceAt"]:
            kept.append(case)
            continue
        if case["status"] == "pending":
            if not session(now):
                finish(s, case, "inconclusive", "session-ended-before-entry")
                continue
            if at < case["observedAt"]:
                kept.append(case)
                continue
            risk = 1.5*case["atr"]
            if not positive(risk) or risk/price > .05:
                finish(s, case, "inconclusive", "invalid-stop-distance")
                continue
            sign = 1 if case["direction"] == "LONG" else -1
            case.update(status="open", entrySpot=price, entrySourceAt=at,
                        stop=price-sign*risk, target=price+sign*2*risk, risk=risk)
            for name, arm in case["arms"].items():
                cap = arm["referenceCapitalEur"]
                allocation = min(cap*arm["exposureCap"],
                                 max(0., (cap*RISK_FRACTION-FIXED_COST)/
                                     (COST_RATE+LEVERAGE*risk/price)))
                if allocation < 10:
                    arm.update(status="inconclusive", netEur=None,
                               reason="insufficient-model-risk-budget")
                    stats(s, name)["inconclusive"] += 1
                    continue
                arm.update(status="open", allocationEur=allocation,
                           costEur=allocation*COST_RATE+FIXED_COST)
                stats(s, name)["entries"] += 1
        else:
            sign = 1 if case["direction"] == "LONG" else -1
            for name, arm in case["arms"].items():
                if arm["status"] == "open":
                    adverse = max(0., -sign*(price-case["entrySpot"])/case["entrySpot"]
                                  *LEVERAGE*arm["allocationEur"]+arm["costEur"])
                    a = stats(s, name)
                    a["maxObservedAdverseEur"] = max(a["maxObservedAdverseEur"], adverse)
            reason = ("stop" if sign*(price-case["stop"]) <= 0 else
                      "target" if sign*(price-case["target"]) >= 0 else
                      "session-end" if not session(now) else
                      "time-limit" if at-case["entrySourceAt"] >= 300*MINUTE else None)
            if reason:
                finish(s, case, "closed", reason, price, at)
                continue
        case.update(lastObservedAt=now, lastSourceAt=at)
        kept.append(case)
    s["active"] = kept
    found = candidate(market, quote, now) if valid else None
    if not found:
        return s
    side, bar = found
    if bar <= s["lastBars"].get(side, -1):
        return s
    s["lastBars"][side] = bar
    s["scenarios"] += 1
    arms = {}
    for name, p in profiles.items():
        if not positive(p.get("capital")) or not positive(p.get("exposure")):
            continue
        a = stats(s, name)
        a["scenarios"] += 1
        blocked = p.get("blocked")
        a["blockedScenarios"] += int(blocked is True)
        arms[name] = dict(status="pending", referenceCapitalEur=p["capital"],
                          exposureCap=min(1., p["exposure"]),
                          originalBlocked=blocked, originalReason=p.get("reason"),
                          originalObservedAt=p.get("observedAt"))
    case = dict(direction=side, barAt=bar, observedAt=now,
                signalSourceAt=at, lastSourceAt=at, lastObservedAt=now,
                signalSpot=price, status="pending", arms=arms,
                spotProxyOnly=True, realOrders=False, brokerFillVerified=False,
                productProfitVerified=False)
    atr, reason = original_atr(bundle, now)
    if not arms or not positive(atr) or len(kept) >= MAX_ACTIVE:
        if len(kept) >= MAX_ACTIVE:
            s["capacityRejected"] += 1
        finish(s, case, "inconclusive", reason or ("capacity" if arms else "profiles-unavailable"))
    else:
        case["atr"] = atr
        s["active"].append(case)
    return s


def active_profiles(conn, now):
    import paper_checkpoint as checkpoint
    import paper_portfolios as portfolios
    import independent_intraday_paper as independent
    result = {}
    for name, policy in portfolios.POLICIES.items():
        ledger = portfolios.Ledger(conn, name)
        row = ledger.execute("SELECT payload FROM bob_paper_control WHERE id=1").fetchone()
        p = row[0] if row else {}
        if (p.get("enabled") is not True or p.get("status") != "running"
                or not number(p.get("checkedAt")) or not 0 <= now-p["checkedAt"] <= GAP):
            continue
        reason = str(p.get("reason") or "")[:240]
        result[name] = dict(capital=p.get("initialCapital"),
                            exposure=policy["exposure_fraction"],
                            blocked=reason.startswith(("Einstieg wartet", "ABWARTEN",
                                "Frühwarn", "Frühimpuls", "Zwei-5m", "Tagesverlust",
                                "Kein passendes", "KO-Schutz", "Risikobudget")),
                            reason=reason, observedAt=p["checkedAt"])
    row = conn.execute(checkpoint.read_sql(checkpoint.INTRADAY),
                       (independent.VERSION,)).fetchone()
    if row:
        for name, p in row[0].get("accounts", {}).items():
            policy = independent.PROFILES.get(name)
            at = p.get("lastObservedAt")
            if policy and number(at) and 0 <= now-at <= GAP:
                reason = p.get("lastWait")
                result[name] = dict(capital=policy["initialEur"],
                    exposure=policy["exposureCap"], reason=reason, observedAt=at,
                    blocked=reason not in ("model-position-open", "model-exit-recorded"))
    return result


def tick(conn, bundle, market, now):
    import paper_checkpoint as checkpoint
    conn.execute("""CREATE TABLE IF NOT EXISTS bob_confirmed_scenario_shadow
                    (id TEXT PRIMARY KEY, payload JSONB NOT NULL)""")
    previous = checkpoint.locked_checkpoint(conn, checkpoint.SHADOW, VERSION)
    old = previous if previous is not None else seed(now)
    found = candidate(market, timing.source(bundle, now, modeled=False), now)
    profiles = active_profiles(conn, now) if found and found[1] > old["lastBars"].get(found[0], -1) else {}
    state = advance(old, bundle, market, now, profiles)
    checkpoint.store(conn, checkpoint.SHADOW, VERSION, previous, state)
    return previous, state, now, profiles


def report(conn):
    import paper_checkpoint as checkpoint
    row = conn.execute(checkpoint.read_sql(checkpoint.SHADOW),
                       (VERSION,)).fetchone()
    if not row:
        return dict(status="awaiting-first-worker-check", realOrders=False)
    s = row[0]
    return dict(status="collecting", version=VERSION, checkedAt=s["checkedAt"],
                startedAt=s["startedAt"], scenarios=s["scenarios"],
                active=len(s["active"]), profiles=s["profiles"],
                latest=(s["active"]+s["recent"])[-1:] if not s["active"] else s["active"][-1:],
                capacityRejected=s["capacityRejected"], spotProxyOnly=True,
                realOrders=False, productProfitVerified=False, brokerFillVerified=False,
                note="Fixed reference capital per opportunity; overlapping scenarios are not a funded account. "
                     "5x spot proxy, 0.6% variable plus 2 EUR assumed round trip cost. "
                     "No backdated entries, no product returns, no ledger changes.")
