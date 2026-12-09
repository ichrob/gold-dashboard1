"""External-only, forward early-warning review. No orders or live rule changes.

Use the existing validated market/issuer snapshot; no polling or Render database.
Each opportunity has fixed observation horizons; these are NOT live trade exits.
"""
import copy
import json
import math
import os
import sqlite3
from datetime import datetime
from zoneinfo import ZoneInfo

VERSION = "early-warning-external-review-v1"
DELAYS = (0, 30, 60, 120)
HORIZONS = (1, 5, 15, 30, 60)
ARM_NAMES = ("early0", "early30", "early60", "early120", "trend_filter", "confirmed")
MAX_ACTIVE = 4
MAX_CASES = 4096
GAP_MS = 90000
TOLERANCE_MS = 45000
ZURICH = ZoneInfo("Europe/Zurich")
CAPITAL = 1000.0
EXPOSURE = 650.0
FEE = 1.0
SLIPPAGE = .0005


def number(value):
    return type(value) in (int, float) and math.isfinite(value)


def external_only():
    if os.environ.get("RENDER") or os.environ.get("RENDER_SERVICE_ID"):
        raise RuntimeError("external executor required")


def usable_warning(market, case, now):
    w = market.get("earlyWarning") or {}
    if market.get("direction") in ("LONG", "SHORT") and market["direction"] != case["direction"]:
        return False
    return (w.get("version") == "early-warning-v2"
            and w.get("available") is True and w.get("state") in ("active", "watch")
            and w.get("comparisonOnly") is True and w.get("affectsApproval") is False
            and w.get("extensionRisk") is not True and w.get("direction") == case["direction"]
            and w.get("signalBarAt") == case["barAt"]
            and number(w.get("expiresAt")) and now < w["expiresAt"]
            and (not number(w.get("invalidationPrice")) or
                 (market["price"] > w["invalidationPrice"] if case["direction"] == "LONG"
                  else market["price"] < w["invalidationPrice"])))


def trend_gate(market, direction):
    # Frozen experimental hypothesis, not a live filter or winner.
    snapshot = market.get("analysisSnapshot") or {}
    adx = snapshot.get("adx")
    frame = ((market.get("dmi") or {}).get("frames") or {}).get("15m") or {}
    if not number(adx) or frame.get("available") is not True:
        return None
    return adx >= 20 and frame.get("direction") == direction


def confirmation_binding(market, case, source, now):
    """Bind a main confirmation to this exact warning episode.

    The warning timestamp is the end of its triggering 5m candle. Normal
    confirmation uses the next closed 5m candle; accelerated confirmation
    uses two later closed 1m candles but retains the triggering 5m open time.
    A same-direction observation without these identities is only an unpaired
    temporal observation and can never enter the confirmed arm.
    """
    w = market.get("earlyWarning") or {}
    confirmation = market.get("confirmationAt")
    analysis_bar = market.get("analysisBarAt")
    mode = market.get("entryTiming")
    if market.get("direction") != case["direction"]:
        return False, "confirmation-direction-missing"
    if not number(confirmation):
        return False, "confirmation-source-missing"
    if (w.get("version") != "early-warning-v2" or
            w.get("signalBarAt") != case["barAt"] or
            w.get("direction") != case["direction"]):
        return False, "different-warning-episode"
    if (confirmation <= max(case["barAt"], case["startedAt"])
            or confirmation > source or confirmation > now
            or not number(w.get("expiresAt")) or confirmation > w["expiresAt"]):
        return False, "confirmation-time-unbound"
    if mode == "five-minute-confirmation":
        if not number(analysis_bar) or analysis_bar != case["barAt"] or confirmation != analysis_bar + 300000:
            return False, "normal-confirmation-setup-unbound"
    elif mode == "two-minute-follow-through-v1":
        if not number(analysis_bar) or analysis_bar + 300000 != case["barAt"]:
            return False, "accelerated-confirmation-setup-unbound"
    else:
        return False, "confirmation-mode-unverified"
    return True, mode


def product_entry(selection, quotes, market, now, earliest):
    # Reuse established complete product/KO/plan admission rather than
    # trusting a quote or ranking label. Native EUR only in this cohort.
    from paper_shadow_studies import chosen_product
    from paper_simulation import stamp
    eligible = {k: v for k, v in quotes.items() if isinstance(v, dict)
                and (v.get("metadata") or {}).get("currency") == "EUR"
                and not v.get("paperFxConversion")}
    found, reason = chosen_product(selection, eligible, market, now)
    if not found:
        return {"status": "unpriced", "reason": reason}
    choice, raw, q, guard = found
    ask_at = stamp(q.get("askAt"))
    if (not number(ask_at) or not earliest <= ask_at <= now
            or q.get("paperNativeQuote") or q.get("paperFxConversion")):
        return {"status": "unpriced", "reason": "no-new-native-eur-ask"}
    units = math.floor((EXPOSURE - FEE) / (q["ask"] * (1 + SLIPPAGE)))
    if units < 1:
        return {"status": "unpriced", "reason": "whole-unit-budget"}
    return {"status": "observing", "isin": choice["isin"], "scope": "XAU/USD",
            "direction": choice["direction"], "entryAsk": q["ask"], "entryAskAt": ask_at,
            "entryBid": q["bid"], "entrySource": q.get("source"),
            "entryDebit": units*q["ask"]*(1+SLIPPAGE)+FEE, "units": units,
            "entryKo": guard, "brokerExecutionVerified": False}


def product_observe(p, market, quotes, now, due=None):
    """No fictitious KO settlement or executable stop. Missing proof is unknown."""
    from paper_ko_guard import assess, terminal
    from paper_simulation import fresh_quote, stamp
    if p.get("status") != "observing":
        return None
    raw = quotes.get(p["isin"]) or {}
    if terminal(raw, p["isin"]):
        p.update(status="unpriced", reason="product-terminal-settlement-unknown")
        return None
    if (raw.get("metadata") or {}).get("currency") != "EUR":
        p.update(status="unpriced", reason="native-eur-identity-unavailable")
        return None
    scoped = {**market, "plan": {"unit": "USD/oz", "direction": p["direction"]}}
    guard, reason = assess(p, raw, scoped, now)
    if not guard or reason or guard["danger"] or guard["crossed"]:
        p.update(status="unpriced", reason="ko-path-or-quote-unverified")
        return None
    if due is None:
        return None
    q = fresh_quote(raw, now, p["isin"])
    bid_at = stamp((q or {}).get("bidAt"))
    if (not q or q.get("paperFxConversion") or q.get("paperNativeQuote")
            or not number(bid_at) or bid_at < due or bid_at <= p["entryAskAt"]):
        return None
    proceeds = p["units"] * q["bid"] * (1-SLIPPAGE) - FEE
    return {"status": "observed-issuer-model", "isin": p["isin"],
            "entryAsk": p["entryAsk"], "entryAskAt": p["entryAskAt"],
            "exitBid": q["bid"], "exitBidAt": bid_at, "exitSource": q.get("source"),
            "units": p["units"], "netEur": round(proceeds-p["entryDebit"], 6),
            "spreadIncluded": True, "feePerSideEur": FEE, "slippagePerSide": SLIPPAGE,
            "brokerExecutionVerified": False, "actualNetVerified": False}


def enter(arm, q, now, product):
    arm.update(status="observing", entryAt=q["sourceAt"], decisionAt=now,
               entrySpot=q["price"], product=product, horizons={})


def seed(market, q, now):
    w = market["earlyWarning"]
    source = q["sourceAt"]
    end = datetime.fromtimestamp(now/1000, ZURICH).replace(hour=21, minute=45, second=0, microsecond=0)
    return {"id": f"{VERSION}:{int(w['signalBarAt'])}:{w['direction']}",
            "version": VERSION, "direction": w["direction"], "barAt": w["signalBarAt"],
            "startedAt": source, "startedObservedAt": now, "lastSourceAt": source,
            "day": datetime.fromtimestamp(source/1000, ZURICH).date().isoformat(),
            "deadlineAt": int(end.timestamp()*1000), "status": "open",
            "initialAdx": (market.get("analysisSnapshot") or {}).get("adx"),
            "arms": {name: {"status": "waiting"} for name in ARM_NAMES},
            "realOrders": False, "liveRulesChanged": False}


def expire(case, reason):
    for arm in case["arms"].values():
        if arm["status"] in ("waiting", "observing"):
            arm.update(status="inconclusive", reason=reason)
    case.update(status="complete", closeReason=reason)
    return case


def advance(case, market, q, now, selections, quotes,
            entry_fn=product_entry, observe_fn=product_observe):
    """Exactly one new original observation. Caller owns durable serialization."""
    c = copy.deepcopy(case)
    if c["status"] != "open":
        return c
    last = c["lastSourceAt"]
    if not q.get("verified"):
        return expire(c, "original-gap") if now-last > GAP_MS else c
    source = q["sourceAt"]
    if source < last or (source == last and now != c["startedObservedAt"]):
        return c
    if source-last > GAP_MS:
        return expire(c, "original-gap")
    if now >= c["deadlineAt"]:
        return expire(c, "session-ended")
    c["lastSourceAt"] = source
    sign = 1 if c["direction"] == "LONG" else -1
    from paper_portfolios import warning_paper_market
    for name, arm in c["arms"].items():
        if arm["status"] == "waiting":
            if name == "confirmed":
                if now-c["startedObservedAt"] >= 30*60000:
                    arm.update(status="no-entry", reason="no-linked-confirmation-in-window")
                    continue
                if not (source > c["startedAt"] and source >= c["startedObservedAt"]
                        and market.get("direction") == c["direction"]):
                    continue
                linked, binding = confirmation_binding(market, c, source, now)
                if not linked:
                    arm["unpairedObservations"] = arm.get("unpairedObservations", 0) + 1
                    arm["lastUnpairedReason"] = binding
                    continue
                arm["confirmationBinding"] = binding
                arm["confirmationAt"] = market["confirmationAt"]
                scoped, selection, earliest = market, selections.get("confirmed", {}), source
            else:
                delay = 0 if name == "trend_filter" else int(name[5:])
                # The delay is measured from receipt of the warning, not
                # from an already-old provider clock. Zero-delay uses the
                # original snapshot, later entries need a newly observed price.
                earliest = c["startedAt"] if delay == 0 else c["startedObservedAt"] + delay*1000
                if source < earliest:
                    if now-earliest > TOLERANCE_MS and delay:
                        arm.update(status="inconclusive", reason="recheck-clock-missed")
                    continue
                if delay and now-earliest > TOLERANCE_MS:
                    arm.update(status="inconclusive", reason="recheck-clock-missed")
                    continue
                if not usable_warning(market, c, now):
                    arm.update(status="no-entry", reason="warning-withdrawn-or-expired")
                    continue
                if name == "trend_filter":
                    gate = trend_gate(market, c["direction"])
                    if gate is not True:
                        arm.update(status="no-entry" if gate is False else "inconclusive",
                                   reason="sideways-filter" if gate is False else "regime-unverified")
                        continue
                scoped, selection = warning_paper_market(market, now), selections.get("warning", {})
            p = entry_fn(selection, quotes, scoped, now, earliest)
            enter(arm, q, now, p)
            continue
        if arm["status"] != "observing":
            continue
        if source <= arm["entryAt"]:
            continue
        p = arm["product"]
        observe_fn(p, market, quotes, now)
        for minutes in HORIZONS:
            key = str(minutes)
            if key in arm["horizons"]:
                continue
            due = arm["entryAt"] + minutes*60000
            if source < due:
                continue
            if source-due > TOLERANCE_MS:
                arm["horizons"][key] = {"status": "inconclusive", "reason": "horizon-clock-missed"}
                continue
            gross = sign * (q["price"]/arm["entrySpot"]-1)*100
            product = observe_fn(p, market, quotes, now, due)
            arm["horizons"][key] = {
                "status": "observed", "dueAt": due, "sourceAt": source, "observedAt": now,
                "spotReturnPct": round(gross, 8), "directionHit": gross > 0,
                "product": product or {"status": "unpriced", "reason": p.get("reason", "new-exit-bid-unavailable")}}
        if len(arm["horizons"]) == len(HORIZONS):
            arm["status"] = "complete"
    if all(a["status"] not in ("waiting", "observing") for a in c["arms"].values()):
        c["status"] = "complete"
    return c


def _initialize(db):
    db.execute("CREATE TABLE IF NOT EXISTS review(id TEXT PRIMARY KEY, active INTEGER NOT NULL, payload TEXT NOT NULL)")
    db.execute("CREATE INDEX IF NOT EXISTS review_active ON review(active)")
    db.execute("""CREATE TABLE IF NOT EXISTS review_receipts(
        slot INTEGER PRIMARY KEY,
        input_sha TEXT NOT NULL,
        state TEXT NOT NULL CHECK(state IN ('committed','skipped','failed')),
        outcome TEXT NOT NULL,
        observed_at INTEGER NOT NULL)""")


def _write_receipt(db, slot, input_sha, state, observed_at, outcome):
    if type(slot) is not int or slot < 0 or type(observed_at) is not int:
        raise ValueError("invalid review receipt clock")
    if (type(input_sha) is not str or len(input_sha) != 64
            or any(c not in "0123456789abcdef" for c in input_sha)):
        raise ValueError("invalid review receipt digest")
    if state not in ("committed", "skipped", "failed"):
        raise ValueError("invalid review receipt state")
    if type(outcome) is not str or not outcome or len(outcome) > 80:
        raise ValueError("invalid review receipt outcome")
    prior = db.execute(
        "SELECT input_sha,state,outcome,observed_at FROM review_receipts WHERE slot=?",
        (slot,)).fetchone()
    if prior:
        if prior[0] != input_sha:
            raise ValueError("conflicting review receipt")
        # A research receipt is append-only. In particular, a duplicate retry
        # cannot turn a prior failure or committed observation into success.
        return {"slot": slot, "inputSha": prior[0], "state": prior[1],
                "outcome": prior[2], "observedAt": prior[3]}
    db.execute("INSERT INTO review_receipts VALUES(?,?,?,?,?)",
               (slot, input_sha, state, outcome, observed_at))
    return {"slot": slot, "inputSha": input_sha, "state": state,
            "outcome": outcome, "observedAt": observed_at}


def record_receipt(path, slot, input_sha, state, observed_at, outcome):
    """Record a non-executing research result without replaying a paper event."""
    external_only()
    from pathlib import Path
    path = Path(path)
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    with sqlite3.connect(path, timeout=2) as db:
        _initialize(db)
        db.execute("BEGIN IMMEDIATE")
        return _write_receipt(db, slot, input_sha, state, observed_at, outcome)


def _tick(db, warning_eligible, quality, market, selections, quotes, now,
          *, advance_fn=advance, total_count=None):
    rows = db.execute("SELECT id,payload FROM review WHERE active=1 LIMIT ?", (MAX_ACTIVE,)).fetchall()
    active = 0
    for key, raw in rows:
        before = json.loads(raw)
        after = advance_fn(before, market, quality, now, selections, quotes)
        active += after["status"] == "open"
        if before != after:
            db.execute("UPDATE review SET active=?,payload=? WHERE id=?",
                       (int(after["status"] == "open"), json.dumps(after, allow_nan=False), key))
    if not warning_eligible(market, quality, now):
        return {"status": "observed", "active": active, "newCase": False}
    # Already-confirmed opportunities are not evidence of a warning lead.
    if market.get("direction") == market["earlyWarning"]["direction"]:
        return {"status": "simultaneous-main", "active": active, "newCase": False}
    new = seed(market, quality, now)
    if db.execute("SELECT 1 FROM review WHERE id=?", (new["id"],)).fetchone():
        return {"status": "duplicate-warning", "active": active, "newCase": False}
    count = db.execute("SELECT count(*) FROM review").fetchone()[0] if total_count is None else total_count
    if active >= MAX_ACTIVE or count >= MAX_CASES:
        return {"status": "capacity-deferred", "active": active, "newCase": False}
    if new["deadlineAt"]-now < 60*60000:
        return {"status": "session-horizon-too-short", "active": active, "newCase": False}
    new = advance_fn(new, market, quality, now, selections, quotes)
    db.execute("INSERT INTO review VALUES(?,?,?)", (new["id"], 1, json.dumps(new, allow_nan=False)))
    return {"status": "started", "active": active+1, "newCase": True}


def tick(path, bundle, market, selections, quotes, now, receipt=None):
    external_only()
    import early_warning_spot_study as original
    from pathlib import Path
    path = Path(path)
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    quality = original.original(bundle, market, now)
    # Do not promote an estimated price or an ambiguous 5m close.
    spot = bundle.get("spots") or {}
    if spot.get("estimated") is not False:
        quality["verified"] = False
    with sqlite3.connect(path, timeout=2) as db:
        _initialize(db)
        db.execute("BEGIN IMMEDIATE")
        result = _tick(db, original.warning_eligible, quality, market, selections, quotes, now)
        if receipt is not None:
            saved = _write_receipt(
                db, receipt["slot"], receipt["inputSha"], "committed",
                receipt["observedAt"], result["status"])
            result = {**result, "receipt": saved}
        return result


def summarize(cases):
    """Compare paired outcomes, show missing cases, never promote live rules."""
    from collections import Counter
    result = {}
    for name in ARM_NAMES:
        status = Counter(c["arms"][name]["status"] for c in cases)
        reasons = Counter(c["arms"][name].get("reason") for c in cases
                          if c["arms"][name].get("reason"))
        horizons = {}
        for minutes in HORIZONS:
            key = str(minutes)
            outcomes = [(c, c["arms"][name].get("horizons", {}).get(key)) for c in cases]
            valid = [(c, h) for c, h in outcomes if h and h["status"] == "observed"]
            products = [h["product"] for _, h in valid if h["product"]["status"] == "observed-issuer-model"]
            paired = []
            same_product = []
            # Keep abstention separate from a missing observation. It is
            # meaningful only against a measured baseline opportunity.
            no_entry = []
            for c in cases:
                base = c["arms"]["early0"].get("horizons", {}).get(key)
                if c["arms"][name]["status"] == "no-entry" and base and base["status"] == "observed":
                    no_entry.append(base)
            for c, h in valid:
                baseline = c["arms"]["early0"].get("horizons", {}).get(key)
                if baseline and baseline["status"] == "observed":
                    paired.append((c["day"], h["spotReturnPct"]-baseline["spotReturnPct"]))
                    a, b = h["product"], baseline["product"]
                    if (a["status"] == b["status"] == "observed-issuer-model"
                            and a["isin"] == b["isin"]):
                        same_product.append(a["netEur"]-b["netEur"])
            days = sorted({d for d, _ in paired})
            # Shared chronological split for every arm and horizon, not a
            # per-arm split selected according to outcomes.
            cohort_days = sorted({c["day"] for c in cases})
            validation = [v for d, v in paired if d in cohort_days[10:]]
            horizons[key] = {"observed": len(valid), "unknownOrNoEntry": len(cases)-len(valid),
                             "directionHits": sum(h["directionHit"] for _, h in valid),
                             "spotReturnSumPct": round(sum(h["spotReturnPct"] for _, h in valid), 8),
                             "pricedModelCases": len(products),
                             "netModelEurSum": round(sum(p["netEur"] for p in products), 6) if products else None,
                             "costModelLosses": sum(p["netEur"] < 0 for p in products),
                             "pairedSpotCases": len(paired), "pairedSpotDays": len(days),
                             "pairedNoEntryCases": len(no_entry),
                             "baselineDirectionalLossesAvoided": sum(h["spotReturnPct"] < 0 for h in no_entry),
                             "baselineDirectionalGainsMissed": sum(h["spotReturnPct"] > 0 for h in no_entry),
                             "baselinePricedModelLossesAvoided": sum(
                                 h["product"]["status"] == "observed-issuer-model" and h["product"]["netEur"] < 0
                                 for h in no_entry),
                             "baselinePricedModelGainsMissed": sum(
                                 h["product"]["status"] == "observed-issuer-model" and h["product"]["netEur"] > 0
                                 for h in no_entry),
                             "pairedSpotDifferencePctSum": round(sum(v for _,v in paired), 8),
                             "validationPairs": len(validation),
                             "validationDifferencePctSum": round(sum(validation), 8) if validation else None,
                             "sameIsinPairedCases": len(same_product),
                             "sameIsinNetModelDifferenceEur": round(sum(same_product), 6) if same_product else None,
                             "minimumResearchCoverage": len(days)>=20 and len(paired)>=100 and len(validation)>=50}
        result[name] = {"armStates": dict(status), "lossAndBlockReasons": dict(reasons), "horizons": horizons}
    return {"version": VERSION, "cases": len(cases), "arms": result,
            "realOrders": False, "brokerExecutionVerified": False,
            "actualNetVerified": False, "strategyWinnerConfirmed": False,
            "automaticPolicyChanges": False}


def report(path):
    external_only()
    from pathlib import Path
    if not Path(path).is_file():
        return summarize([])
    uri = Path(path).resolve().as_uri()+"?mode=ro"
    with sqlite3.connect(uri, uri=True, timeout=2) as db:
        rows = db.execute("SELECT payload FROM review ORDER BY id LIMIT ?", (MAX_CASES+1,)).fetchall()
        try:
            receipts = dict(db.execute(
                "SELECT state,count(*) FROM review_receipts GROUP BY state").fetchall())
        except sqlite3.OperationalError:
            receipts = {}
    if len(rows)>MAX_CASES:
        raise ValueError("review capacity exceeded")
    return {**summarize([json.loads(raw) for raw, in rows]),
            "researchReceiptStates": {state: receipts.get(state, 0)
                                      for state in ("committed", "skipped", "failed")}}


if __name__ == "__main__":
    import argparse
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("state", help="separate local review SQLite database")
    print(json.dumps(report(parser.parse_args().state), allow_nan=False, separators=(",", ":")))
