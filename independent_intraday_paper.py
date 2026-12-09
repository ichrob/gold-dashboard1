"""Independent, forward-only intraday spot-proxy accounts; EMA A/B/C controls.

Started only at first live tick after release; no backfill, issuer prices,
DEGIRO orders, trading permissions or changes to the existing 15 accounts.
A confirmed closed 5m breakout with a 15m trend is compared against a
faster original 1m/5m continuation model. A model entry is NOT a product fill.
"""
import copy
import json
import math
from datetime import datetime
from zoneinfo import ZoneInfo

import intraday_timing_study as timing
import rapid_leverage_study as rapid
import paper_ema_paired_cohort as paired_cohort

VERSION = "independent-intraday-paper-20261123-v1"
MINUTE = 60000
LEVERAGE_PROXY = 5.0
VARIABLE_ROUND_TRIP_COST = .006
FIXED_ROUND_TRIP_COST_EUR = 2.0
RISK_BUDGET = .01
DAILY_LOSS_CAP = .03
MAX_HOLD_MINUTES = 300
MAX_EPOCH_RESTARTS_PER_DAY = 3
MAX_ARCHIVED_EPOCH_SUMMARIES = 8
SOURCE_AUDIT_CADENCE_MS = 60000
MAX_SOURCE_AUDIT_COUNT = 1000000
EMA_MIN_COMPLETE_CASES_FOR_REVIEW = 30
EMA_FORWARD_VALIDATION_VERSION = "ema-forward-review-v1"
EMA_PAIRED_SAMPLE_LIMIT = 8
PROFILES = {
    "early800": dict(initialEur=800.0, exposureCap=.35,
        title="800 EUR · 5m-Ausbruch / 15m-Bestaetigung · 1h neutral erlaubt",
        reference="trend800nov"),
    "flex1000": dict(initialEur=1000.0, exposureCap=.50,
        title="1000 EUR · 1m/5m-Folgebewegung · EMA bis 2,5 ATR",
        reference="normal1000nov", emaPolicy="fixed_2p5_atr"),
    "ema_fixedpct1000": dict(initialEur=1000.0, exposureCap=.50,
        title="1000 EUR · EMA-Abstand max. 0,5 % (fix)",
        reference="normal1000nov", emaPolicy="fixed_0p5_pct"),
    "ema_fixedatr1000": dict(initialEur=1000.0, exposureCap=.50,
        title="1000 EUR · EMA-Abstand max. 1,5 ATR (Kontrolle)",
        reference="normal1000nov", emaPolicy="fixed_1p5_atr"),
    "ema_adaptiveatr1000": dict(initialEur=1000.0, exposureCap=.50,
        title="1000 EUR · EMA-Abstand dynamisch 1,5–2,5 ATR",
        reference="normal1000nov", emaPolicy="adaptive_1p5_2p5_atr"),
}
NEW_EMA_COMPARISON_PROFILES = (
    "ema_fixedpct1000", "ema_fixedatr1000", "ema_adaptiveatr1000")
NOTE = ("Fuenf getrennte prospektive Schattenkonten auf originalen XAU/USD-Spotkursen; "
        "drei EMA-Kontrollen beginnen erst ab dem ersten neuen produktiven Tick. "
        "Nur mathematische 5x-Spot-Proxys mit angenommenen 0,6 Prozent variablen "
        "Roundtrip-Kosten und 2 EUR je Abschluss; keine Emittenten-Geld/Briefkurse, "
        "keine KO-Produktgewinne, keine Ausfuehrungen, keine Echtgeldorders. "
        "Stops und Exits nur beim naechsten tatsaechlich beobachteten Kurs. "
        "Datenluecken bleiben unbewertet; kein rueckwirkendes Auffuellen. "
        "Nach Beobachtungsluecken beginnt nur eine neue isolierte Paper-Epoche "
        "mit frischem fiktivem Kapital; alte Ergebnisse bleiben ungeklärt.")


def finite(v):
    return type(v) in (float, int) and math.isfinite(v)


def positive(v):
    return finite(v) and v > 0


def session(now):
    local = datetime.fromtimestamp(now / 1000, ZoneInfo("Europe/Zurich"))
    return (local.weekday() < 5 and (8 <= local.hour < 21 or
            (local.hour == 21 and local.minute < 45)))


def seed(now):
    return dict(version=VERSION, startedAt=now, checkedAt=None,
        originalMinuteSourceAudit=None,
        accounts={name:dict(startedAt=now,emaRejectedChecks=0,
            initialEur=policy["initialEur"],
            balanceEur=policy["initialEur"], markedEquityEur=policy["initialEur"],
            peakEur=policy["initialEur"], day=None, dayOpeningEur=policy["initialEur"],
            dayRealizedEur=0.0, position=None, entries=0, exits=0, wins=0,
            losses=0, inconclusive=0, opportunities=0, lastSignal=None,
            lastExitAt=None, lastWait="awaiting-new-original-signal",
            lastObservedAt=None, lastModelNetEur=0.0, recent=[], epoch=1,
             epochStartedAt=(now if name in NEW_EMA_COMPARISON_PROFILES else None),
             priorEpochs=0, archivedEntries=0,
             archivedExits=0, archivedWins=0, archivedLosses=0,
             archivedInconclusive=0, archivedOpportunities=0,
             archivedKnownModelNetEur=0.0,
             archivedUnknownCapitalAtRiskEur=0.0,
             archivedRecent=[], opportunityHistoryComplete=True,
             unknownRiskHistoryComplete=True,
             epochRestartsDay=None, epochRestartsToday=0)
            for name,policy in PROFILES.items()}, realOrders=False)


def original_15m_direction(bundle, now):
    """Strict recent closed 15m context, independent of the hourly main gate."""
    raw = (((bundle or {}).get("history") or {}).get("bars_by_tf") or {}).get("15m")
    if not isinstance(raw, list):
        return None
    step = 15 * MINUTE
    valid = [b for b in raw if isinstance(b, dict)
             and type(b.get("openTime")) is int
             and b["openTime"] + step <= now]
    last = valid[-5:]
    if len(last) != 5:
        return None
    sources = {x.get("source") for x in last}
    if (len(sources) != 1 or not next(iter(sources)) or
            any(x.get("instrument") != "XAU/USD" or
                x.get("isOpen") is not False or x.get("providerIsOpen") is True
                or x.get("estimated") is True or x["openTime"] % step
                or not all(positive(x.get(k)) for k in
                           ("open", "high", "low", "close"))
                or not x["low"] <= min(x["open"],x["close"]) <=
                    max(x["open"],x["close"]) <= x["high"]
                for x in last)
            or any(b["openTime"]-a["openTime"] != step
                   for a,b in zip(last,last[1:]))
            or not 0 <= now-(last[-1]["openTime"]+step) <= step+MINUTE):
        return None
    closes = [x["close"] for x in last]
    average = sum(closes)/len(closes)
    return ("LONG" if closes[-1] > average and closes[-1] > closes[-2]
            else "SHORT" if closes[-1] < average and closes[-1] < closes[-2]
            else None)


def _ema_gate(name, five, reference, side, atr):
    """Causal, signal-close EMA admission for matched 1m/5m paper arms.

    The only variable among the three NEW arms is the permitted EMA stretch.
    The adaptive slope uses completed original 5m bars, never later prices.
    """
    if not (len(five) >= 20 and positive(reference) and positive(atr)
            and side in ("LONG", "SHORT")):
        return dict(accepted=False, reason="ema-input-unavailable")
    closes = [b.get("close") for b in five]
    if not all(positive(v) for v in closes):
        return dict(accepted=False, reason="ema-input-unavailable")
    series = timing.ema(closes, 20)
    gap = abs(reference-series[-1])
    policy = PROFILES[name].get("emaPolicy", "fixed_2p5_atr")
    reason = {
        "fixed_0p5_pct": "ema-over-0p5pct",
        "fixed_1p5_atr": "ema-over-1p5-atr",
        "fixed_2p5_atr": "ema-over-2p5-atr",
        "adaptive_1p5_2p5_atr": "ema-over-adaptive-atr",
    }[policy]
    multiple = None
    if policy == "fixed_0p5_pct":
        threshold = reference * .005
    elif policy == "fixed_1p5_atr":
        multiple = 1.5
        threshold = multiple * atr
    elif policy == "fixed_2p5_atr":
        multiple = 2.5
        threshold = multiple * atr
    else:
        sign = 1 if side == "LONG" else -1
        slope_atr = sign * (series[-1]-series[-4]) / atr
        aligned = sign * (reference-series[-1]) > 0
        # More room ONLY with a demonstrably stronger same-direction trend.
        # Flat/contradictory EMA slope stays at the conservative 1.5 ATR.
        multiple = (2.5 if aligned and slope_atr >= .5 else
                    2.0 if aligned and slope_atr >= .25 else 1.5)
        threshold = multiple * atr
    return dict(accepted=gap<=threshold, reason=None if gap<=threshold else reason,
                gapAtr=round(gap/atr, 5), limitAtr=multiple,
                gapPct=round(100*gap/reference, 5), rule=policy)

def _original_minutes(bundle, now, signal_context):
    if signal_context is None:
        return timing.minute_history(bundle, now, modeled=False)
    if "originalMinutes" not in signal_context:
        signal_context["originalMinutes"] = timing.minute_history(bundle, now, modeled=False)
    return signal_context["originalMinutes"]


def _continuation_context(bundle, now, signal_context=None):
    # Unlike the 800 EUR 5m-breakout arm, this 1000 EUR *1m* arm must not
    # wait for a NEW 5m close. The old shared 90s 5m freshness gate wrongly
    # blocked valid, newly closed 1m continuation signals for most of each
    # 5-minute interval. Reuse 120 contiguous ORIGINAL 1m candles, and derive
    # 5m volatility/context causally from those exact same originals.
    minute, error = _original_minutes(bundle, now, signal_context)
    if not minute:
        return None, error or "no-original-1m"
    sources = {b.get("source") for b in minute}
    if len(sources) != 1 or not next(iter(sources)):
        return None, "original-minute-source-unverified"
    five = timing.aggregate(minute, 5, now)[-20:]
    if len(five) != 20 or any(b.get("estimated") is True for b in five):
        return None, "no-original-5m-context"
    atr = rapid.atr5(five)
    if not positive(atr):
        return None, "atr-unavailable"
    latest = minute[-1]
    recent_side = ("LONG" if latest["close"] > latest["open"] else
                   "SHORT" if latest["close"] < latest["open"] else None)
    fast = rapid.fast_signals(minute, now)["fast1m-impulse"]
    # The 5m *entry* alternative still requires a genuinely newly completed
    # 5m bar; an old 5m candle is never promoted to a fresh entry signal.
    five_signal = (rapid.candidate_signals([],now,original_bars=five)
                   if 0 <= now-five[-1]["closeTime"] <= 90000 else {})
    follow = next((x for x in ("breakout", "impulse")
                   if five_signal.get(x,{}).get("direction") == recent_side
                   and recent_side in ("LONG", "SHORT")
                   and recent_side == ("LONG" if five[-1]["close"] > five[-2]["close"]
                                       else "SHORT")), None)
    if fast.get("direction") in ("LONG", "SHORT"):
        side=fast["direction"]
        clock=fast["closedAt"]
        kind="original-1m-follow-through"
        reference=fast["signalClose"]
    elif follow:
        side=recent_side
        clock=five_signal[follow]["closedAt"]
        kind="original-5m-follow-through"
        reference=five[-1]["close"]
    else:
        return None, "no-1m-5m-continuation"
    return (five, atr, side, clock, kind, reference), None


def _signals(bundle, now, name, not_before=None, signal_context=None):
    if name == "early800":
        # This arm intentionally trades only immediately after an original
        # completed 5m breakout confirmed by separately closed 15m bars.
        five, error = rapid.original_five_minute_bars(bundle, now)
        if not five:
            return None, error or "no-original-5m"
        atr = rapid.atr5(five)
        if not positive(atr):
            return None, "atr-unavailable"
        breakout = rapid.candidate_signals([], now, original_bars=five)["breakout"]
        side = breakout.get("direction")
        if side not in ("LONG", "SHORT"):
            return None, "no-5m-breakout"
        if original_15m_direction(bundle, now) != side:
            return None, "no-15m-alignment"
        return dict(direction=side, closedAt=breakout["closedAt"],
                    signalKind="5m-breakout-15m-confirmed", atr=atr,
                    referenceClose=five[-1]["close"]), None

    # Reuse only the common, account-independent calculation from this
    # very same observation. Epoch cutoffs and EMA rules remain per account.
    if signal_context is None:
        context, error = _continuation_context(bundle, now)
    else:
        if "continuation" not in signal_context:
            signal_context["continuation"] = _continuation_context(bundle, now, signal_context)
        context, error = signal_context["continuation"]
    if context is None:
        return None, error
    five, atr, side, clock, kind, reference = context
    # Ignore already-closed signals at the moment a new paper arm starts.
    if finite(not_before) and clock <= not_before:
        return None, "awaiting-new-signal-after-gap"
    gate = _ema_gate(name, five, reference, side, atr)
    if not gate["accepted"]:
        return None, gate["reason"]
    return dict(direction=side, closedAt=clock,signalKind=kind,atr=atr,
                referenceClose=reference, emaGate=gate), None

def _model_net(p, spot):
    sign = 1 if p["direction"] == "LONG" else -1
    gross = p["allocatedEur"] * LEVERAGE_PROXY * sign * (
        spot/p["entrySpot"] - 1)
    costs = p["allocatedEur"]*VARIABLE_ROUND_TRIP_COST+FIXED_ROUND_TRIP_COST_EUR
    # An independent spot-proxy assumption, never a broker KO bound.
    return max(-p["allocatedEur"], gross-costs)




def _archived_unknown_risk(account):
    """Legacy epoch-2 data had recent archived positions but no total.

    Recover only the exact risk of retained original archive entries. If
    older archives were rotated away, explicitly mark it a lower bound.
    """
    recorded = account.get("archivedUnknownCapitalAtRiskEur")
    if finite(recorded) and recorded >= 0:
        return recorded, account.get("unknownRiskHistoryComplete", True)
    recent = account.get("archivedRecent") or []
    observed = [r.get("unknownCapitalAtRiskEur") for r in recent]
    complete = (len(recent) == account.get("priorEpochs", 0)
                and all(finite(v) and v >= 0 for v in observed))
    return sum(v for v in observed if finite(v) and v >= 0), complete


def _observation_gap_evidence(position, price, now, valid, previous_worker_at):
    """Bounded clocks at the *original* point a paper outcome becomes unknown.

    A gap can result from worker observation timing, original spot-source
    timing or both. Never infer a stop fill inside the interval.
    """
    original_at = position.get("lastSourceAt")
    source_at = price.get("at") if valid and isinstance(price, dict) else None
    worker_gap = (now-previous_worker_at
                  if finite(now) and finite(previous_worker_at) else None)
    original_gap = (source_at-original_at
                    if finite(source_at) and finite(original_at) else None)
    reasons = []
    if finite(worker_gap) and worker_gap > 90000:
        reasons.append("worker-observation-gap-over-90s")
    if valid and finite(original_gap) and original_gap > 90000:
        reasons.append("original-spot-clock-gap-over-90s")
    if not valid:
        reasons.append("original-spot-not-fresh-or-unverified")
    if not reasons:
        reasons.append("gap-evidence-insufficient")
    return dict(checkedAt=now, previousWorkerAt=previous_worker_at,
                previousOriginalSpotAt=original_at,
                nextOriginalSpotAt=source_at if valid else None,
                workerObservationGapMs=worker_gap,
                originalSpotSourceGapMs=original_gap,
                originalSpotVerified=bool(valid),
                causeCodes=reasons, outcomeVerified=False,
                reconstructedExit=False, brokerFillVerified=False)


def _restart_independent_epoch(state, name, now, day):
    """Quarantine unknown P/L; fresh capital means a NEW independent study epoch.

    Never settle a price gap, invent a stop fill, or combine equity across epochs.
    Three restarts per Zurich day prevent unbounded resets during bad feeds.
    """
    old = state["accounts"][name]
    restarts = (old.get("epochRestartsToday", 0)
                if old.get("epochRestartsDay") == day else 0)
    if restarts >= MAX_EPOCH_RESTARTS_PER_DAY:
        old["lastWait"] = "unresolved-epoch-restart-cap"
        old["markedEquityEur"] = None
        return False
    p = old["position"]
    closed_net = round(old["balanceEur"] - old["initialEur"], 4)
    archive = dict(epoch=old.get("epoch", 1), endedAt=now,
                   reason="unresolved-observation-gap",
                   unknownPositionEnteredAt=p.get("enteredAt"),
                   unknownCapitalAtRiskEur=round(p["allocatedEur"], 4),
                   gapObservation=(p.get("gapObservation") if
                                   isinstance(p.get("gapObservation"),dict) else None),
                   knownClosedModelNetEur=closed_net, entries=old["entries"],
                   exits=old["exits"], wins=old["wins"], losses=old["losses"],
                   inconclusive=old["inconclusive"],
                   outcomeVerified=False, productProfitVerified=False,
                   brokerFillVerified=False)
    fresh = seed(now)["accounts"][name]
    fresh["startedAt"] = old.get("startedAt", state["startedAt"])
    fresh["emaRejectedChecks"] = old.get("emaRejectedChecks", 0)
    fresh["gateAudit"] = copy.deepcopy(old.get("gateAudit"))
    fresh["epoch"] = old.get("epoch", 1) + 1
    fresh["epochStartedAt"] = now
    fresh["priorEpochs"] = old.get("priorEpochs", 0) + 1
    for key, source in (("archivedEntries", "entries"),
                        ("archivedExits", "exits"),
                        ("archivedWins", "wins"),
                        ("archivedLosses", "losses"),
                        ("archivedInconclusive", "inconclusive")):
        fresh[key] = old.get(key, 0) + old[source]
    fresh["archivedOpportunities"] = (
        old.get("archivedOpportunities", 0) + old["opportunities"])
    fresh["opportunityHistoryComplete"] = old.get(
        "opportunityHistoryComplete", old.get("priorEpochs", 0) == 0)
    fresh["archivedKnownModelNetEur"] = round(
        old.get("archivedKnownModelNetEur", 0.0) + closed_net, 4)
    # Worst-case capital at risk in an unresolved *model* position; not
    # an observed or realized loss. Preserve a bounded aggregate even after
    # the per-epoch archive's last-eight-detail rotation.
    prior_unknown, prior_complete = _archived_unknown_risk(old)
    fresh["archivedUnknownCapitalAtRiskEur"] = round(
        prior_unknown + p["allocatedEur"], 4)
    fresh["unknownRiskHistoryComplete"] = prior_complete
    fresh["archivedRecent"] = (
        old.get("archivedRecent", []) + [archive])[-MAX_ARCHIVED_EPOCH_SUMMARIES:]
    fresh["epochRestartsDay"] = day
    fresh["epochRestartsToday"] = restarts + 1
    fresh["lastObservedAt"] = now
    fresh["lastWait"] = "new-independent-epoch-awaiting-future-signal"
    # No old candle may open a trade in the new epoch, even with a fresh spot.
    state["accounts"][name] = fresh
    return True


# Fixed, private-data-free audit taxonomy for observable model checks.
# Counts are *evaluator ticks*, NEVER independent trading opportunities.
ENTRY_GATE_CATEGORY_KEYS = (
    "model-position", "source-or-candle", "signal-not-found",
    "trend-confirmation", "ema-distance", "signal-timing",
    "risk-budget", "spot-chase", "session", "source-gap",
    "other-or-unclassified")
ENTRY_GATE_CODES = frozenset((
    "awaiting-new-original-signal", "awaiting-new-original-spot",
    "original-spot-not-fresh", "original-spot-before-signal",
    "original-minute-source-unverified", "no-original-1m",
    "no-original-5m", "no-original-5m-context", "no-5m-breakout",
    "no-15m-alignment", "no-1m-5m-continuation",
    "minute-evidence-invalid", "minute-history-gap",
    "five-minute-signal-not-fresh", "atr-unavailable",
    "ema-input-unavailable", "ema-over-0p5pct", "ema-over-1p5-atr",
    "ema-over-2p5-atr", "ema-over-adaptive-atr",
    "signal-too-old", "awaiting-new-signal-after-gap",
    "signal-already-used", "confirmed-main-opposes",
    "spot-extended-from-closed-signal", "stop-risk-unavailable",
    "risk-budget-unavailable", "daily-loss-cap", "cooldown",
    "session-paused", "model-position-open", "model-exit-recorded",
    "unresolved-observation-gap", "unresolved-epoch-restart-cap",
    "new-independent-epoch-awaiting-future-signal",
))


def _gate_code(reason):
    # Never expose an arbitrary external error, quote, user input or free text.
    return reason if isinstance(reason, str) and reason in ENTRY_GATE_CODES else "other-or-unclassified"


def _gate_category(code):
    if code in ("model-position-open", "model-exit-recorded",
                "awaiting-new-original-spot"):
        return "model-position"
    if code in ("unresolved-observation-gap", "unresolved-epoch-restart-cap",
                "new-independent-epoch-awaiting-future-signal"):
        return "source-gap"
    if code in ("no-5m-breakout", "no-1m-5m-continuation"):
        return "signal-not-found"
    if code in ("no-15m-alignment", "confirmed-main-opposes"):
        return "trend-confirmation"
    if code.startswith("ema-over-") or code == "ema-input-unavailable":
        return "ema-distance"
    if code in ("signal-too-old", "awaiting-new-signal-after-gap",
                "signal-already-used", "cooldown"):
        return "signal-timing"
    if code in ("risk-budget-unavailable", "daily-loss-cap", "stop-risk-unavailable"):
        return "risk-budget"
    if code == "spot-extended-from-closed-signal":
        return "spot-chase"
    if code == "session-paused":
        return "session"
    if code in ("original-spot-not-fresh", "original-spot-before-signal",
                "original-minute-source-unverified", "no-original-1m",
                "no-original-5m", "no-original-5m-context",
                "minute-evidence-invalid", "minute-history-gap",
                "five-minute-signal-not-fresh", "atr-unavailable",
                "awaiting-new-original-signal"):
        return "source-or-candle"
    return "other-or-unclassified"


def _total(account, k):
    if not isinstance(account, dict):
        return 0
    a, b = account.get("archived" + k, 0), account.get(k.lower(), 0)
    if type(a) is not int or a < 0 or type(b) is not int or b < 0:
        return None
    return a + b


def _audit_entry_gate(previous, current, now):
    """Attach bounded, prospective daily gate evidence to pure model output.

    Does not create a signal, fill, trade, equity, stop, cost or price.
    A tick already evaluated is not counted again.
    """
    previous_at = previous.get("checkedAt") if isinstance(previous, dict) else None
    if (not finite(now) or (finite(previous_at) and now <= previous_at)
            or current.get("checkedAt") != now):
        return current
    old_accounts = previous.get("accounts", {}) if isinstance(previous, dict) else {}
    day = datetime.fromtimestamp(now / 1000, ZoneInfo("Europe/Zurich")).date().isoformat()
    for name in PROFILES:
        account = current.get("accounts", {}).get(name)
        if not isinstance(account, dict):
            continue
        before = old_accounts.get(name) if isinstance(old_accounts, dict) else None
        original_audit = account.get("gateAudit")
        if not isinstance(original_audit, dict) or original_audit.get("localDay") != day:
            audit = dict(localDay=day, checks=0, categories={}, entryEvents=0,
                         exitEvents=0, unknownOutcomeEvents=0, epochRestartEvents=0)
        else:
            audit = copy.deepcopy(original_audit)
        code = _gate_code(account.get("lastWait"))
        category = _gate_category(code)
        counts = audit["categories"]
        counts[category] = counts.get(category, 0) + 1
        audit["checks"] += 1
        audit["lastAt"] = now
        audit["lastCode"] = code
        audit["lastCategory"] = category
        entry0 = _total(before, "Entries")
        entry1 = _total(account, "Entries")
        exit0 = _total(before, "Exits")
        exit1 = _total(account, "Exits")
        gap0 = _total(before, "Inconclusive")
        gap1 = _total(account, "Inconclusive")
        for value, old, field in (
            (entry1, entry0, "entryEvents"),
            (exit1, exit0, "exitEvents"),
            (gap1, gap0, "unknownOutcomeEvents")):
            if value is not None and old is not None and value > old:
                audit[field] += value - old
        epoch0 = before.get("epoch", 1) if isinstance(before, dict) else 1
        epoch1 = account.get("epoch", 1)
        if type(epoch1) is int and type(epoch0) is int and epoch1 > epoch0:
            audit["epochRestartEvents"] += epoch1 - epoch0
        # Never imply that 10,000 checks represent 10,000 trade opportunities.
        account["gateAudit"] = audit
    return current


SIZING_STUDY_VERSION = "paired-fixed-reference-sizing-v1"
SIZING_STUDY_RISKS = {"half": .005, "threeQuarter": .0075, "control": .01}
SIZING_STUDY_MIN_PAIRED = 30


def _sizing_allocations(entry, stop_risk):
    """Same assumed costs and exposure ceiling, only planned risk varies."""
    if not positive(entry) or not positive(stop_risk):
        return None
    per_eur=VARIABLE_ROUND_TRIP_COST+LEVERAGE_PROXY*stop_risk/entry
    cap=1000.*PROFILES["flex1000"]["exposureCap"]
    amounts={name:min(cap,max(0.,(1000.*risk-FIXED_ROUND_TRIP_COST_EUR)/per_eur))
             for name,risk in SIZING_STUDY_RISKS.items()}
    return amounts


def _sizing_seed(now):
    return dict(version=SIZING_STUDY_VERSION,startedAt=now,observedEntries=0,
        pairedEntries=0,pairedClosed=0,unknown=0,excludedMinimumAllocation=0,
        identicalAllocationPairs=0,arms={name:dict(netEur=0.,wins=0,losses=0,
            flat=0,costEur=0.,sumAllocatedEur=0.,peakNetEur=0.,
            maxClosedDrawdownEur=0.,stopRiskOvershoots=0)
            for name in SIZING_STUDY_RISKS})


def _sizing_entry(state,p,now):
    study=state.setdefault("pairedSizing",_sizing_seed(now))
    study["observedEntries"]+=1
    amounts=_sizing_allocations(p["entrySpot"],p["risk"])
    if amounts is None or any(v<10. for v in amounts.values()):
        study["excludedMinimumAllocation"]+=1
        return
    # Store only admission-time quantities. All variants follow this one
    # original position's exact observed entry/exit path; no new feed calls.
    p["pairedSizingAllocations"]=amounts
    study["pairedEntries"]+=1
    study["identicalAllocationPairs"]+=int(len(set(amounts.values()))==1)


def _sizing_unknown(state,p):
    if "pairedSizingAllocations" in p:
        state["pairedSizing"]["unknown"]+=1


def _sizing_close(state,p,spot):
    amounts=p.get("pairedSizingAllocations")
    if amounts is None:
        return
    study=state["pairedSizing"]
    study["pairedClosed"]+=1
    for name,allocation in amounts.items():
        arm=study["arms"][name]
        net=_model_net(dict(p,allocatedEur=allocation),spot)
        cost=allocation*VARIABLE_ROUND_TRIP_COST+FIXED_ROUND_TRIP_COST_EUR
        arm["netEur"]=round(arm["netEur"]+net,4)
        arm["costEur"]=round(arm["costEur"]+cost,4)
        arm["sumAllocatedEur"]=round(arm["sumAllocatedEur"]+allocation,4)
        arm["wins"]+=int(net>0)
        arm["losses"]+=int(net<0)
        arm["flat"]+=int(net==0)
        arm["peakNetEur"]=max(arm["peakNetEur"],arm["netEur"])
        arm["maxClosedDrawdownEur"]=max(arm["maxClosedDrawdownEur"],
            round(arm["peakNetEur"]-arm["netEur"],4))
        planned=cost+allocation*LEVERAGE_PROXY*p["risk"]/p["entrySpot"]
        arm["stopRiskOvershoots"]+=int(net < -planned-0.0001)


def _sizing_report(study):
    base=dict(version=SIZING_STUDY_VERSION,referenceCapitalEur=1000,
        modelOnly=True,realOrders=False,brokerFillVerified=False,
        productProfitVerified=False,strategyWinnerConfirmed=False,
        automaticPolicyChanges=False,continuousFundedAccount=False,
        pairedSameEntryExit=True,minimumPairedClosures=SIZING_STUDY_MIN_PAIRED,
        note=("Matched sizing on research-only original spot path; costs assumed. "
              "No capital compounding or policy changes; unknown/excluded cases "
              "not priced; smaller sizing cannot change the modeled exit path."))
    if not isinstance(study,dict) or study.get("version")!=SIZING_STUDY_VERSION:
        return dict(base,status="awaiting-first-eligible-entry",pairedClosed=0,arms=[])
    paired=study["pairedClosed"]
    rows=[]
    for name,risk in SIZING_STUDY_RISKS.items():
        a=study["arms"][name]
        rows.append(dict(a,arm=name,plannedStopRiskPct=round(risk*100,4),
            plannedStopRiskEur=1000*risk,
            averageAllocationEur=round(a["sumAllocatedEur"]/paired,2) if paired else None,
            differenceVsControlEur=round(a["netEur"]-study["arms"]["control"]["netEur"],4)))
    return dict(base,status="descriptive-review-required" if paired>=SIZING_STUDY_MIN_PAIRED else "collecting",
        startedAt=study["startedAt"],observedEntries=study["observedEntries"],
        pairedEntries=study["pairedEntries"],pairedClosed=paired,
        unknown=study["unknown"],excludedMinimumAllocation=study["excludedMinimumAllocation"],
        identicalAllocationPairs=study["identicalAllocationPairs"],
        pending=study["pairedEntries"]-paired-study["unknown"],arms=rows)


COST_IMPROVEMENT_VERSION = "cost-aware-paired-v1"
COST_MIN_NET_REWARD_RISK = 1.0
PROTECT_MIN_FAVORABLE_R = 1.0
PROTECT_NET_BUFFER_R = .1


def _cost_improvement_seed(now):
    return dict(version=COST_IMPROVEMENT_VERSION,startedAt=now,entries=0,
        closed=0,unknown=0,baselineNetEur=0.,entryFilterNetEur=0.,
        profitProtectionNetEur=0.,combinedNetEur=0.,filteredClosed=0,
        filteredBaselineNetEur=0.,filteredWins=0,filteredLosses=0,
        protectedClosed=0,earlierProtectedExit=0,improvedProtection=0,
        worsenedProtection=0)


def _cost_improvement_entry(state,p,now):
    """Freeze a prospective cost filter and a cost-aware stop hypothesis.

    Reuse the existing reference path; never affect admission or stops in
    the control or live ledger. No additional data collection or DB query.
    """
    a=p["allocatedEur"]
    price=p["entrySpot"]
    gross_stop=a*LEVERAGE_PROXY*p["risk"]/price
    gross_target=a*LEVERAGE_PROXY*abs(p["target"]-price)/price
    cost=a*VARIABLE_ROUND_TRIP_COST+FIXED_ROUND_TRIP_COST_EUR
    ratio=(gross_target-cost)/(gross_stop+cost)
    break_even_distance=price*cost/(a*LEVERAGE_PROXY)
    sign=1 if p["direction"]=="LONG" else -1
    p["costImprovement"]=dict(version=COST_IMPROVEMENT_VERSION,
        admitted=ratio>=COST_MIN_NET_REWARD_RISK,netRewardRisk=ratio,
        protectiveLevel=price+sign*(break_even_distance+PROTECT_NET_BUFFER_R*p["risk"]),
        armed=False,exitNetEur=None,exitSourceAt=None)
    study=state.setdefault("costImprovement",_cost_improvement_seed(now))
    study["entries"]+=1


def _cost_improvement_observe(p,spot,at):
    c=p.get("costImprovement")
    if not isinstance(c,dict) or c.get("version")!=COST_IMPROVEMENT_VERSION or c["exitNetEur"] is not None:
        return
    sign=1 if p["direction"]=="LONG" else -1
    if c["armed"] and sign*(spot-c["protectiveLevel"])<=0:
        # The observed price, not an invented fill at the planned stop.
        c.update(exitNetEur=_model_net(p,spot),exitSourceAt=at)
    elif (sign*(spot-p["entrySpot"])>=PROTECT_MIN_FAVORABLE_R*p["risk"]
            and sign*(spot-c["protectiveLevel"])>0):
        c["armed"]=True


def _cost_improvement_unknown(state,p):
    if p.get("costImprovement"):
        state["costImprovement"]["unknown"]+=1


def _cost_improvement_close(state,p,baseline,at):
    c=p.get("costImprovement")
    if not c:
        return
    study=state["costImprovement"]
    protection=c["exitNetEur"] if c["exitNetEur"] is not None else baseline
    accepted=c["admitted"]
    study["closed"]+=1
    for name,value in (("baselineNetEur",baseline),
                       ("entryFilterNetEur",baseline if accepted else 0.),
                       ("profitProtectionNetEur",protection),
                       ("combinedNetEur",protection if accepted else 0.)):
        study[name]=round(study[name]+value,4)
    if not accepted:
        study["filteredClosed"]+=1
        study["filteredBaselineNetEur"]=round(study["filteredBaselineNetEur"]+baseline,4)
        study["filteredWins"]+=int(baseline>0)
        study["filteredLosses"]+=int(baseline<0)
    study["protectedClosed"]+=int(c["armed"])
    study["earlierProtectedExit"]+=int(c["exitSourceAt"] is not None and c["exitSourceAt"]<at)
    study["improvedProtection"]+=int(protection>baseline+0.0001)
    study["worsenedProtection"]+=int(protection<baseline-0.0001)


def _cost_improvement_report(study):
    base=dict(version=COST_IMPROVEMENT_VERSION,modelOnly=True,realOrders=False,
        strategyWinnerConfirmed=False,automaticPolicyChanges=False,
        minNetRewardRisk=COST_MIN_NET_REWARD_RISK,
        protectionTriggerR=PROTECT_MIN_FAVORABLE_R,
        protectionNetBufferR=PROTECT_NET_BUFFER_R,
        minimumReviewCases=30,productProfitVerified=False,
        note=("Same original reference path, fixed admission-time cost assumptions. "
              "Filter represents abstention on the original opportunities only; "
              "no replacement trades or account return. Protection uses next "
              "observed quote, not guaranteed stop execution; comparison ends "
              "at control exit. Gaps excluded from all matched results."))
    if not isinstance(study,dict) or study.get("version")!=COST_IMPROVEMENT_VERSION:
        return dict(base,status="awaiting-first-eligible-entry",closed=0)
    out=dict(base,**{k:v for k,v in study.items() if k!="version"})
    out["status"]="descriptive-review-required" if study["closed"]>=30 else "collecting"
    out["pending"]=study["entries"]-study["closed"]-study["unknown"]
    return out


LOSS_EVIDENCE_VERSION = "risk-loss-evidence-v1"
LOSS_EXIT_CODES = ("stop-observed","target-observed","session-end-observed",
                   "time-limit-observed","no-progress-observed")


def _record_risk_loss_evidence(state, position, net, spot, reason, now):
    """Bounded descriptive evidence; never infer a causal optimum."""
    evidence=state.setdefault("lossEvidence",dict(version=LOSS_EVIDENCE_VERSION,
        startedAt=now,closed=0,losses=0,flat=0,wins=0,netEur=0.,
        assumedCostsEur=0.,costTurnedGrossGainIntoLoss=0,
        observedStopRiskExceeded=0,lossAfterFavorableMove=0,
        excursionCoveredClosures=0,byExit={},byDirection={}))
    cost=position["allocatedEur"]*VARIABLE_ROUND_TRIP_COST+FIXED_ROUND_TRIP_COST_EUR
    sign=1 if position["direction"]=="LONG" else -1
    gross=sign*(spot-position["entrySpot"])/position["entrySpot"]*LEVERAGE_PROXY*position["allocatedEur"]
    evidence["closed"]+=1
    evidence["losses"]+=int(net<0)
    evidence["wins"]+=int(net>0)
    evidence["flat"]+=int(net==0)
    evidence["netEur"]=round(evidence["netEur"]+net,4)
    evidence["assumedCostsEur"]=round(evidence["assumedCostsEur"]+cost,4)
    evidence["costTurnedGrossGainIntoLoss"]+=int(gross>0 and net<0)
    planned=cost+position["allocatedEur"]*LEVERAGE_PROXY*position["risk"]/position["entrySpot"]
    evidence["observedStopRiskExceeded"]+=int(net<0 and -net>planned+0.0001)
    if position.get("excursionVersion")==LOSS_EVIDENCE_VERSION:
        evidence["excursionCoveredClosures"]+=1
        evidence["lossAfterFavorableMove"]+=int(net<0 and position["observedFavorableR"]>=1.)
    for field,key in (("byExit",reason if reason in LOSS_EXIT_CODES else "other"),
                      ("byDirection",position["direction"] if position["direction"] in ("LONG","SHORT") else "other")):
        row=evidence[field].setdefault(key,dict(closed=0,losses=0,netEur=0.))
        row["closed"]+=1
        row["losses"]+=int(net<0)
        row["netEur"]=round(row["netEur"]+net,4)
    evidence["lastClosedAt"]=now


def _risk_loss_report(state, total_closed):
    raw=state.get("lossEvidence")
    if not isinstance(raw,dict) or raw.get("version")!=LOSS_EVIDENCE_VERSION:
        return dict(status="awaiting-instrumented-closures",closed=0,
                    totalStudyClosures=total_closed,causalConclusion=False,
                    automaticPolicyChanges=False)
    out=copy.deepcopy(raw)
    out.update(status="descriptive-only",totalStudyClosures=total_closed,
               coverageComplete=raw["closed"]==total_closed,
               causalConclusion=False,automaticPolicyChanges=False,
               observedPricesOnly=True)
    hints=[]
    if raw["costTurnedGrossGainIntoLoss"]:
        hints.append("compare-cost-aware-entry-threshold")
    if raw["observedStopRiskExceeded"]:
        hints.append("review-stop-overshoot-and-position-sizing")
    if raw["lossAfterFavorableMove"]:
        hints.append("compare-cost-aware-profit-protection")
    if raw["byExit"].get("no-progress-observed",{}).get("losses"):
        hints.append("compare-entry-confirmation-and-no-progress-exit")
    out["researchHypotheses"]=hints
    return out


def _advance_core(old, bundle, market, now, research=False, research_cap=None,
                  signal_context=None):
    # Isolated fixed-reference research opportunities; default rules unchanged.
    """Pure testable transition. Never rewrites existing paper control tables."""
    state=copy.deepcopy(old)
    if not finite(now) or now <= 0 or (
            finite(state.get("checkedAt")) and now <= state["checkedAt"]):
        return state
    state["checkedAt"]=now
    price=timing.source(bundle, now, modeled=False)
    valid=price["available"] and not price["estimated"]
    # Independent, bounded evidence ONLY. Open paper positions do not hide
    # changes in 120 consecutive original 1m candle quality.
    if not research:
        _sample_minute_source_health(state,bundle,now,signal_context)
    original_minute_inspection=None
    profiles = {"flex1000": PROFILES["flex1000"]} if research else PROFILES
    for name,policy in profiles.items():
        # Existing accounts remain untouched; new arms are created on this
        # first live tick, and may only trade subsequently closed signals.
        if name not in state["accounts"]:
            state["accounts"][name] = seed(now)["accounts"][name]
        a=state["accounts"][name]
        previous_worker_at=a.get("lastObservedAt")
        a["lastObservedAt"]=now
        dt=datetime.fromtimestamp(now/1000,ZoneInfo("Europe/Zurich"))
        day=dt.date().isoformat()
        if a["day"] != day:
            a["day"]=day
            a["dayOpeningEur"]=a["initialEur"] if research else a["balanceEur"]
            a["dayRealizedEur"]=0.0
        p=a["position"]
        if p is not None:
            if p.get("unresolved") is True:
                if research and p.get("researchGapDay") == day:
                    a["lastWait"]="research-gap-quarantine"
                    a["markedEquityEur"]=None
                elif (valid and finite(p.get("lastSourceAt"))
                        and price["at"] > p["lastSourceAt"]):
                    _restart_independent_epoch(state, name, now, day)
                else:
                    a["lastWait"]="unresolved-observation-gap"
                    a["markedEquityEur"]=None
                continue
            worker_gap=(finite(previous_worker_at) and
                        now-previous_worker_at>90000)
            source_gap=(valid and finite(p.get("lastSourceAt")) and
                        price["at"]-p["lastSourceAt"]>90000)
            unavailable_gap=(not valid and finite(p.get("lastObservedAt")) and
                             now-p["lastObservedAt"]>90000)
            # During research a repeated stale/duplicate original quote is
            # not a fresh observation, even if worker heartbeats continue.
            research_stale_gap=(research and finite(p.get("lastSourceAt"))
                and now-p["lastSourceAt"]>90000
                and (not valid or price["at"]<=p["lastSourceAt"]))
            if worker_gap or source_gap or unavailable_gap or research_stale_gap:
                p["unresolved"]=True
                if research:
                    p["researchGapDay"]=day
                    _sizing_unknown(state,p)
                    _cost_improvement_unknown(state,p)
                p["gapObservation"]=_observation_gap_evidence(
                    p, price, now, valid, previous_worker_at)
                a["inconclusive"]+=1
                a["markedEquityEur"]=None
                a["lastWait"]="unresolved-observation-gap"
                continue
            if not valid or price["at"]<=p["lastSourceAt"]:
                a["lastWait"]="awaiting-new-original-spot"
                continue
            sign=1 if p["direction"]=="LONG" else -1
            spot=price["price"]
            net=_model_net(p,spot)
            a["markedEquityEur"]=round(a["balanceEur"]+net if research
                                      else max(0,a["balanceEur"]+net),4)
            held=price["at"]-p["entrySourceAt"]
            movement=sign*(spot-p["entrySpot"])
            if research and p.get("excursionVersion")==LOSS_EVIDENCE_VERSION:
                p["observedFavorableR"]=max(p["observedFavorableR"],movement/p["risk"])
                p["observedAdverseR"]=max(p["observedAdverseR"],-movement/p["risk"])
            exit_reason=("stop-observed" if sign*(spot-p["stop"])<=0 else
                         "target-observed" if sign*(spot-p["target"])>=0 else
                         "session-end-observed" if not session(now) else
                         "time-limit-observed" if held>=MAX_HOLD_MINUTES*MINUTE else
                         "no-progress-observed" if held >= (45 if name=="early800"
                             else 20)*MINUTE and movement<.25*p["risk"] else None)
            if research:
                _cost_improvement_observe(p,spot,price["at"])
            if exit_reason:
                a["balanceEur"]=round(a["balanceEur"]+net if research
                                      else max(0,a["balanceEur"]+net),4)
                a["markedEquityEur"]=a["balanceEur"]
                a["lastModelNetEur"]=round(a["balanceEur"]-a["initialEur"],4)
                a["dayRealizedEur"]+=net
                a["exits"]+=1
                a["wins"]+=int(net>0)
                a["losses"]+=int(net<=0)
                a["lastExitAt"]=now
                a["peakEur"]=max(a["peakEur"],a["balanceEur"])
                if research:
                    _record_risk_loss_evidence(state,p,net,spot,exit_reason,now)
                    _sizing_close(state,p,spot)
                    _cost_improvement_close(state,p,net,price["at"])
                    state["maxKnownClosedDrawdownEur"]=max(
                        state.get("maxKnownClosedDrawdownEur",0),
                        a["peakEur"]-a["balanceEur"])
                    for cap_name in p.get("researchComparedCaps",[]):
                        evidence=state.setdefault("afterCapOutcomes",{}).setdefault(
                            cap_name,dict(closed=0,netEur=0.,wins=0,losses=0))
                        evidence["closed"]+=1
                        evidence["netEur"]=round(evidence["netEur"]+net,4)
                        evidence["wins"]+=int(net>0)
                        evidence["losses"]+=int(net<0)
                a["recent"]=(a["recent"]+[dict(direction=p["direction"],
                    signalKind=p["signalKind"],entryAt=p["enteredAt"],
                    exitAt=now,entrySourceAt=p["entrySourceAt"],
                    exitSourceAt=price["at"],exitReason=exit_reason,
                    modelNetEur=round(net,4),
                    signalKey=p.get("signalKey"),
                    assumedRoundtripCostEur=round(
                        p["allocatedEur"]*VARIABLE_ROUND_TRIP_COST+
                        FIXED_ROUND_TRIP_COST_EUR,4),
                    spotProxyOnly=True,
                    productProfitVerified=False,brokerFillVerified=False)])[-8:]
                a["position"]=None
                a["lastWait"]="model-exit-recorded"
            else:
                if movement>=p["risk"]:
                    proposed=p["entrySpot"]
                    if sign*(proposed-p["stop"])>0:p["stop"]=proposed
                if movement>=1.5*p["risk"]:
                    proposed=spot-sign*.85*p["risk"]
                    if sign*(proposed-p["stop"])>0:p["stop"]=proposed
                p["lastSourceAt"]=price["at"]
                p["lastObservedAt"]=now
                a["lastWait"]="model-position-open"
            continue
        if not valid:
            a["lastWait"]="original-spot-not-fresh"
            continue
        if not session(now):
            a["lastWait"]="session-paused"
            continue
        if not research and a["dayRealizedEur"]<=-DAILY_LOSS_CAP*a["dayOpeningEur"]:
            a["lastWait"]="daily-loss-cap"
            continue
        if finite(a.get("lastExitAt")) and now-a["lastExitAt"]<3*MINUTE:
            a["lastWait"]="cooldown"
            continue
        signal_args = {} if signal_context is None else {"signal_context": signal_context}
        sig, reason=_signals(bundle,now,name,
                             not_before=a.get("epochStartedAt"), **signal_args)
        if sig is None:
            a["lastWait"]=reason
            if reason in ("minute-evidence-invalid", "minute-history-gap",
                          "mixed-minute-sources"):
                if original_minute_inspection is None:
                    original_minute_inspection=_minute_quality_diagnostic(
                        bundle,now)
                a["lastMinuteEvidenceQuality"]=dict(
                    original_minute_inspection,observedAt=now,
                    originalGateReason=reason)
            if reason and reason.startswith("ema-over-"):
                # Per-tick checks, not unique trade opportunities.
                a["emaRejectedChecks"] = a.get("emaRejectedChecks", 0) + 1
            continue
        side=sig["direction"]
        if (finite(a.get("epochStartedAt"))
                and sig["closedAt"] <= a["epochStartedAt"]):
            a["lastWait"]="awaiting-new-signal-after-gap"
            continue
        if not 0 <= now-sig["closedAt"] <= (2 if name=="early800" else 20)*MINUTE:
            a["lastWait"]="signal-too-old"
            continue
        if price["at"]<sig["closedAt"]:
            a["lastWait"]="original-spot-before-signal"
            continue
        # Preserve main signal as an independent opposition veto, not as the
        # source or the mandatory permission for an experiment in NEUTRAL.
        if (isinstance(market,dict) and market.get("ready") is True
                and market.get("priceFresh") is True
                and market.get("direction") in ("LONG","SHORT")
                and market["direction"] != side and finite(market.get("dataAt"))
                and abs(market["dataAt"]-price["at"])<=2000):
            a["lastWait"]="confirmed-main-opposes"
            continue
        # The fast entry must still be close enough to an independently closed
        # source candle. A wider main EMA/signal-age gate is not carte blanche.
        max_chase=.9*sig["atr"] if name=="early800" else 1.2*sig["atr"]
        if abs(price["price"]-sig["referenceClose"]) > max_chase:
            a["lastWait"]="spot-extended-from-closed-signal"
            continue
        key=str((sig["closedAt"],side,sig["signalKind"]))
        if key==a["lastSignal"]:
            a["lastWait"]="signal-already-used"
            continue
        if research:
            by_kind=state.setdefault("researchLastSignalByKind",{})
            kind=side+":"+sig["signalKind"]
            if sig["closedAt"]<=by_kind.get(kind,-1):
                a["lastWait"]="signal-already-used"
                continue
            by_kind[kind]=sig["closedAt"]
        a["lastSignal"]=key
        a["opportunities"]+=1
        stop_risk=(1.5 if name=="early800" else 1.2)*sig["atr"]
        if not (positive(stop_risk) and stop_risk/price["price"] <= .05):
            a["lastWait"]="stop-risk-unavailable"
            continue
        potential_cost=FIXED_ROUND_TRIP_COST_EUR
        per_eur=VARIABLE_ROUND_TRIP_COST+LEVERAGE_PROXY*stop_risk/price["price"]
        if per_eur<=0:
            a["lastWait"]="risk-budget-unavailable"
            continue
        capital=a["initialEur"] if research else a["balanceEur"]
        allocation=min(capital*policy["exposureCap"],
                       max(0,(capital*RISK_BUDGET-potential_cost)/per_eur))
        if allocation<10:
            a["lastWait"]="risk-budget-unavailable"
            continue
        if (research and research_cap is not None and
                a["dayRealizedEur"] <= -research_cap*a["dayOpeningEur"]):
            state["uniqueDailyCapBlocked"]=state.get("uniqueDailyCapBlocked",0)+1
            state["lastDailyCapBlockedSignal"]=key
            state["lastDailyCapBlockedAt"]=now
            a["lastWait"]="daily-loss-cap"
            continue
        sign=1 if side=="LONG" else -1
        a["position"]=dict(direction=side,signalKind=sig["signalKind"],
            enteredAt=now,entrySourceAt=price["at"],lastSourceAt=price["at"],
            lastObservedAt=now,entrySpot=price["price"],allocatedEur=allocation,
            risk=stop_risk,stop=price["price"]-sign*stop_risk,
            target=price["price"]+sign*(2 if name=="early800" else 1.8)*stop_risk,
            signalKey=key, signalClosedAt=sig["closedAt"],
            entryEmaGapAtr=(sig.get("emaGate") or {}).get("gapAtr"),
            entryEmaLimitAtr=(sig.get("emaGate") or {}).get("limitAtr"),
            realOrders=False,brokerFillVerified=False,productProfitVerified=False)
        if research:
            a["position"].update(excursionVersion=LOSS_EVIDENCE_VERSION,
                observedFavorableR=0.,observedAdverseR=0.)
            if research_cap is None:
                _sizing_entry(state,a["position"],now)
                _cost_improvement_entry(state,a["position"],now)
        a["entries"]+=1
        marked=a["balanceEur"]+_model_net(a["position"],price["price"])
        a["markedEquityEur"]=round(marked if research else max(0,marked),4)
        a["lastWait"]="model-position-open"
    return state



def _new_ema_forward_review(now, account, interrupted=False):
    """Start evidence on the FIRST tick of this release, without backfilling."""
    exits = account.get("exits", 0)
    epoch = account.get("epoch", 1)
    opening_balance=account.get("balanceEur")
    return dict(version=EMA_FORWARD_VALIDATION_VERSION, startedAt=now,
                baselineExits=exits if type(exits) is int and exits >= 0 else 0,
                startEpoch=epoch if type(epoch) is int and epoch >= 1 else 1,
                qualifiedClosedCases=0, excludedClosedCases=0,
                qualifiedModelNetEur=0.0,
                startBalanceEur=(opening_balance if positive(opening_balance)
                                 else None),
                interrupted=bool(interrupted), modelOnly=True,
                realOrders=False, productProfitVerified=False)


def _ema_forward_shape(raw):
    return (isinstance(raw, dict) and
            raw.get("version") == EMA_FORWARD_VALIDATION_VERSION
            and positive(raw.get("startedAt"))
            and all(type(raw.get(k)) is int and 0 <= raw[k] <= 1000000
                    for k in ("baselineExits", "qualifiedClosedCases",
                              "excludedClosedCases"))
            and type(raw.get("startEpoch")) is int and raw["startEpoch"] >= 1
            and positive(raw.get("startBalanceEur"))
            and finite(raw.get("qualifiedModelNetEur"))
            and abs(raw["qualifiedModelNetEur"]) <= 10000000
            and type(raw.get("interrupted")) is bool
            and raw.get("realOrders") is False
            and raw.get("productProfitVerified") is False)


def _ema_forward_exit_valid(event, started_at, account):
    """Original, prospective CLOSED spot-proxy record; no guessed fills."""
    if not isinstance(event, dict) or not isinstance(account, dict):
        return False
    if not (isinstance(event.get("signalKey"), str)
            and bool(event["signalKey"])
            and event.get("direction") in ("LONG", "SHORT")
            and event.get("exitReason") in
                ("stop-observed", "target-observed", "session-end-observed",
                 "time-limit-observed", "no-progress-observed")
            and event.get("spotProxyOnly") is True
            and event.get("productProfitVerified") is False
            and event.get("brokerFillVerified") is False
            and all(positive(event.get(k))
                    for k in ("entryAt", "exitAt", "entrySourceAt",
                              "exitSourceAt"))
            and event["entryAt"] > started_at
            and event["entrySourceAt"] > started_at
            and event["exitAt"] >= event["entryAt"]
            and event["exitSourceAt"] > event["entrySourceAt"]
            and event.get("exitAt") == account.get("lastExitAt")
            and finite(event.get("modelNetEur"))
            and finite(event.get("assumedRoundtripCostEur"))
            and event["assumedRoundtripCostEur"] >= FIXED_ROUND_TRIP_COST_EUR):
        return False
    return True


def _track_forward_ema_review(old, current, now):
    """Only add audit metadata to a completed market transition.

    No mutation of the input, strategy signals, allocation, stops or exits.
    A legacy position closed during first activation is never counted.
    """
    if not isinstance(old, dict) or not isinstance(current, dict):
        return current
    if current.get("checkedAt") == old.get("checkedAt"):
        return current
    old_accounts = old.get("accounts") if isinstance(old.get("accounts"), dict) else {}
    accounts = current.get("accounts") if isinstance(current.get("accounts"), dict) else {}
    for name in NEW_EMA_COMPARISON_PROFILES:
        a = accounts.get(name)
        if not isinstance(a, dict):
            continue
        previous = old_accounts.get(name)
        previous = previous if isinstance(previous, dict) else {}
        prior = previous.get("emaForwardReview")
        if not _ema_forward_shape(prior):
            # Keep a corrupt formerly present tracker fail-closed.
            a["emaForwardReview"] = _new_ema_forward_review(
                now, a, interrupted="emaForwardReview" in previous)
            continue
        tracker = copy.deepcopy(prior)
        a["emaForwardReview"] = tracker
        if (a.get("epoch") != previous.get("epoch")
                or type(a.get("inconclusive")) is not int
                or type(previous.get("inconclusive")) is not int
                or a["inconclusive"] > previous["inconclusive"]):
            tracker["interrupted"] = True
        before, after = previous.get("exits"), a.get("exits")
        if type(before) is not int or type(after) is not int or after-before not in (0, 1):
            tracker["interrupted"] = True
            continue
        if after == before:
            continue
        event = (a.get("recent") or [])[-1] if isinstance(a.get("recent"), list) and a.get("recent") else None
        if _ema_forward_exit_valid(event, tracker["startedAt"], a):
            tracker["qualifiedClosedCases"] += 1
            tracker["qualifiedModelNetEur"] = round(
                tracker["qualifiedModelNetEur"] + event["modelNetEur"], 4)
        else:
            tracker["excludedClosedCases"] += 1
    return current


def _ema_forward_report(account):
    if not isinstance(account, dict):
        return None
    raw = account.get("emaForwardReview")
    if not _ema_forward_shape(raw):
        return None
    completed = account.get("exits")
    if (type(completed) is not int or completed < raw["baselineExits"]
            or account.get("epoch") != raw["startEpoch"]
            or raw["qualifiedClosedCases"] + raw["excludedClosedCases"] >
               completed - raw["baselineExits"]):
        return None
    return dict(version=EMA_FORWARD_VALIDATION_VERSION,
                startedAt=raw["startedAt"],
                qualifiedClosedCases=raw["qualifiedClosedCases"],
                excludedClosedCases=raw["excludedClosedCases"],
                startBalanceEur=round(raw["startBalanceEur"],2),
                qualifiedModelNetEur=round(raw["qualifiedModelNetEur"],2),
                qualifiedModelReturnOnStartingBalancePct=round(
                    100*raw["qualifiedModelNetEur"]/raw["startBalanceEur"],4),
                interrupted=raw["interrupted"], readOnly=True,
                legacyBackfilled=False, realOrders=False,
                productProfitVerified=False)


RISK_STUDY_VERSION = "fixed-reference-risk-budget-v1"
RISK_STUDY_CAPS = {"control3": .03, "extended5": .05, "researchOnly": None}
RISK_STUDY_MIN_EXITS = 30


def _risk_study_seed(now):
    base=seed(now)
    a=base["accounts"]["flex1000"]
    a["epochStartedAt"]=now
    base["accounts"]={"flex1000":a}
    base["uniqueDailyCapBlocked"]=0
    return base


RISK_DAILY_VERSION = "risk-daily-observed-delta-v1"
RISK_DAILY_RETAINED = 7


def _daily_risk_totals(study):
    rows={}
    for name in RISK_STUDY_CAPS:
        state=study["arms"][name]
        a=state["accounts"]["flex1000"]
        loss=state.get("lossEvidence") or {}
        rows[name]=dict(entries=_total(a,"Entries"),closed=_total(a,"Exits"),
            wins=_total(a,"Wins"),unknown=_total(a,"Inconclusive"),
            capBlocked=state.get("uniqueDailyCapBlocked",0),
            netEur=round(a.get("archivedKnownModelNetEur",0)+a["balanceEur"]-a["initialEur"],4),
            instrumentedClosures=loss.get("closed",0),
            assumedCostsEur=loss.get("assumedCostsEur",0.),
            stopOvershoots=loss.get("observedStopRiskExceeded",0),
            lossAfterFavorableMove=loss.get("lossAfterFavorableMove",0),
            grossGainCostLoss=loss.get("costTurnedGrossGainIntoLoss",0))
    return rows


def _rollup_daily_risk(previous, rows):
    """Constant-size aggregate of older observed days, not original records."""
    out=copy.deepcopy(previous) if isinstance(previous,dict) else dict(
        observedDays=0,firstDay=None,lastDay=None,checks=0,gapsOver90s=0,arms={})
    for row in rows:
        day=row["day"]
        if out["lastDay"] is not None and day<=out["lastDay"]:
            raise ValueError("repeated or out-of-order risk observation day")
        out["firstDay"]=out["firstDay"] or day
        out["lastDay"]=day
        out["observedDays"]+=1
        out["checks"]+=row["checks"]
        out["gapsOver90s"]+=row["gapsOver90s"]
        for name in RISK_STUDY_CAPS:
            values=row["arms"][name]
            arm=out["arms"].setdefault(name,dict(positiveNetDays=0,
                negativeNetDays=0,zeroNetDays=0))
            for key,value in values.items():
                arm[key]=round(arm.get(key,0)+value,4)
            net=values["netEur"]
            arm["positiveNetDays"]+=int(net>0)
            arm["negativeNetDays"]+=int(net<0)
            arm["zeroNetDays"]+=int(net==0)
    return out


def _advance_daily_risk(previous,current,now):
    """Observation-day deltas; bounded retention, no retrospective replay."""
    old=previous.get("dailyEvidence")
    day=datetime.fromtimestamp(now/1000,ZoneInfo("Europe/Zurich")).date().isoformat()
    if not isinstance(old,dict) or old.get("version")!=RISK_DAILY_VERSION:
        old=dict(version=RISK_DAILY_VERSION,current=None,recent=[])
    out=copy.deepcopy(old)
    today=out["current"]
    if not today or today["day"]!=day:
        if today:
            history=out["recent"]+[today]
            expired=history[:-RISK_DAILY_RETAINED]
            if expired:
                out["olderObservedRollup"]=_rollup_daily_risk(
                    out.get("olderObservedRollup"),expired)
            out["recent"]=history[-RISK_DAILY_RETAINED:]
        baseline=_daily_risk_totals(previous)
        today=dict(day=day,firstObservedAt=now,lastObservedAt=now,
            checks=0,gapsOver90s=0,baseline=baseline,arms={})
        out["current"]=today
    elif now-today["lastObservedAt"]>90000:
        today["gapsOver90s"]+=1
    today["lastObservedAt"]=now
    today["checks"]+=1
    totals=_daily_risk_totals(current)
    today["arms"]={name:{key:round(value-today["baseline"][name][key],4)
                        for key,value in row.items()} for name,row in totals.items()}
    return out


def _daily_risk_report(daily):
    base=dict(version=RISK_DAILY_VERSION,realOrders=False,modelOnly=True,
        calendar="Europe/Zurich",fullDayCoverageVerified=False,
        strategyWinnerConfirmed=False,automaticPolicyChanges=False,
        retainedPreviousDays=RISK_DAILY_RETAINED,
        note=("Observed deltas since instrumentation, assigned to observation day. "
              "Missing days are not synthesized; no complete market coverage or "
              "causal inference. Known net excludes unknown outcomes."))
    if not isinstance(daily,dict) or daily.get("version")!=RISK_DAILY_VERSION:
        return dict(base,status="awaiting-first-instrumented-check",current=None,recent=[])
    def project(row):
        if not row:
            return None
        return {k:copy.deepcopy(v) for k,v in row.items() if k!="baseline"}
    return dict(base,status="observed",current=project(daily["current"]),
        recent=[project(row) for row in daily["recent"]],
        olderObservedRollup=copy.deepcopy(daily.get("olderObservedRollup")),
        previousObservedDayTotals=_rollup_daily_risk(
            daily.get("olderObservedRollup"),daily["recent"]),
        olderMissingDaysReconstructed=False,originalDeletionAuthorized=False)


def _advance_risk_study(previous, bundle, market, now, signal_context=None):
    if not finite(now) or now<=0:
        return previous
    if not isinstance(previous,dict) or previous.get("version")!=RISK_STUDY_VERSION:
        previous=dict(version=RISK_STUDY_VERSION,startedAt=now,checkedAt=None,
                      arms={n:_risk_study_seed(now) for n in RISK_STUDY_CAPS})
    if finite(previous.get("checkedAt")) and now<=previous["checkedAt"]:
        return previous
    result=dict(version=RISK_STUDY_VERSION,startedAt=previous["startedAt"],
                checkedAt=now,arms={})
    for name,cap in RISK_STUDY_CAPS.items():
        result["arms"][name]=_advance_core(previous["arms"][name],
            bundle,market,now,research=True,research_cap=cap,
            **({} if signal_context is None else {"signal_context": signal_context}))
    p=result["arms"]["researchOnly"]["accounts"]["flex1000"]["position"]
    if p and p["enteredAt"]==now:
        p["researchComparedCaps"]=[
            name for name in ("control3","extended5")
            if result["arms"][name].get("lastDailyCapBlockedAt")==now
            and result["arms"][name].get("lastDailyCapBlockedSignal")==p["signalKey"]]
    # Optional compact learning journal cannot cancel a research trade.
    try:
        result["dailyEvidence"]=_advance_daily_risk(previous,result,now)
    except Exception:
        if "dailyEvidence" in previous:
            result["dailyEvidence"]=previous["dailyEvidence"]
        result["dailyEvidenceError"]="optional-daily-evidence-unavailable"
    return result


def _risk_study_report(study):
    base=dict(version=RISK_STUDY_VERSION,modelOnly=True,realOrders=False,
        productProfitVerified=False,brokerFillVerified=False,
        automaticPolicyChanges=False,strategyWinnerConfirmed=False,
        referenceCapitalEur=1000,perTradePlannedStopRiskPct=1,
        fixedReferencePerOpportunity=True,continuousFundedAccount=False,
        minimumClosedCasesPerArm=RISK_STUDY_MIN_EXITS)
    if not isinstance(study,dict) or study.get("version")!=RISK_STUDY_VERSION:
        return dict(base,status="awaiting-first-live-check",arms=[])
    rows=[]
    for name,cap in RISK_STUDY_CAPS.items():
        state=study["arms"][name]
        a=state["accounts"]["flex1000"]
        known=a.get("archivedKnownModelNetEur",0)+a["balanceEur"]-a["initialEur"]
        rows.append(dict(arm=name,dailyRealizedLossCapPct=100*cap if cap is not None else None,
            entries=_total(a,"Entries"),closed=_total(a,"Exits"),
            wins=_total(a,"Wins"),losses=_total(a,"Losses"),
            unknown=_total(a,"Inconclusive"),
            knownNetAcrossIsolatedEpochsEur=round(known,4),
            maxKnownClosedDrawdownWithinEpochEur=round(state.get("maxKnownClosedDrawdownEur",0),4),
            uniqueDailyCapBlocked=state.get("uniqueDailyCapBlocked",0),
            dayRealizedEur=round(a["dayRealizedEur"],4),
            lastWait=a["lastWait"],positionOpen=bool(a["position"]),
            currentEpoch=a.get("epoch",1),
            lossLearning=_risk_loss_report(state,_total(a,"Exits"))))
    enough=all(r["closed"]>=RISK_STUDY_MIN_EXITS for r in rows)
    return dict(base,status="descriptive-review-required" if enough else "collecting",
        startedAt=study["startedAt"],checkedAt=study["checkedAt"],arms=rows,
        researchAfterCapMatchedClosures=study["arms"]["researchOnly"].get("afterCapOutcomes",{}),
        positionSizing=_sizing_report(study["arms"]["researchOnly"].get("pairedSizing")),
        costImprovement=_cost_improvement_report(study["arms"]["researchOnly"].get("costImprovement")),
        dailyEvidence=(dict(_daily_risk_report(study.get("dailyEvidence")),
                            status="unavailable-optional-daily-evidence-error")
                       if study.get("dailyEvidenceError") else
                       _daily_risk_report(study.get("dailyEvidence"))),
        note=("Same forward flex signals, stop/target, assumed costs and fixed EUR "
              "1000 sizing reference. A/B stop admitting at realized daily "
              "loss 30/50 EUR, C observes without daily cap. Arms are sequential "
              "model opportunities, not funded returns or a matched causal test. "
              "Unknown outcomes excluded, quarantined until a later day. "
              "Only same-tick cap-blocked signals with completed C exits count "
              "in after-cap evidence. The cap is not a guaranteed loss bound."))


def advance(old, bundle, market, now, *, reuse_signal_context=False):
    """Original model transition; independent audits may never block it."""
    # Opt-in private worker only. Never carry evidence across observations.
    signal_args = {"signal_context": {}} if reuse_signal_context else {}
    modeled = _audit_entry_gate(old, _advance_core(old, bundle, market, now, **signal_args), now)
    try:
        study=_advance_risk_study(old.get("riskBudgetStudy"),bundle,market,now, **signal_args)
        if study is not None:
            modeled["riskBudgetStudy"]=study
        modeled.pop("riskBudgetStudyError",None)
    except Exception:
        modeled["riskBudgetStudyError"]="optional-risk-budget-study-unavailable"
    try:
        modeled = paired_cohort.advance(old, modeled, now)
        modeled.pop("emaPairAuditError", None)
    except Exception:
        modeled["emaPairAuditError"] = "optional-forward-pairing-unavailable"
    try:
        tracked = _track_forward_ema_review(old, modeled, now)
        tracked.pop("emaForwardAuditError", None)
        return tracked
    except Exception:
        # An optional research summary cannot cancel a model entry/exit or
        # leak a traceback, broker field, account secret or source content.
        modeled["emaForwardAuditError"] = "optional-forward-review-unavailable"
        return modeled


def _gate_report(raw):
    """Project only fixed, nonfinancial codes from a retained daily count."""
    unavailable = dict(status="not-yet-observed", tradeApproval=False,
                       brokerFillVerified=False)
    if not isinstance(raw, dict):
        return unavailable
    checks = raw.get("checks")
    day = raw.get("localDay")
    if (type(checks) is not int or not 0 <= checks <= 1000000
            or not isinstance(day, str) or len(day) != 10):
        return unavailable
    counts = raw.get("categories")
    if not isinstance(counts, dict):
        return unavailable
    safe_counts = {code: count for code, count in counts.items()
                   if code in ENTRY_GATE_CATEGORY_KEYS
                   and type(count) is int and 0 <= count <= checks}
    if sum(safe_counts.values()) != checks:
        return unavailable
    fields = ("entryEvents", "exitEvents", "unknownOutcomeEvents",
              "epochRestartEvents")
    events = {}
    for field in fields:
        v = raw.get(field)
        if type(v) is not int or not 0 <= v <= checks:
            return unavailable
        events[field] = v
    last = raw.get("lastAt")
    if not finite(last) or last <= 0:
        return unavailable
    return dict(status="observed", localDay=day, checks=checks,
                categories=safe_counts, **events, lastAt=last,
                lastCode=_gate_code(raw.get("lastCode")),
                lastCategory=_gate_category(_gate_code(raw.get("lastCode"))),
                scope="today-evaluator-checks-not-unique-trade-opportunities",
                tradeApproval=False, brokerFillVerified=False)


def last_completed_spot_proxy_exit(account):
    """Sanitize last recorded *current epoch* paper exit, not a broker fill."""
    if not isinstance(account, dict):
        return None
    recent = account.get("recent")
    if not isinstance(recent, list) or not recent:
        return None
    record = recent[-1]
    if not isinstance(record, dict):
        return None
    reasons = ("stop-observed", "target-observed", "session-end-observed",
               "time-limit-observed", "no-progress-observed")
    if (record.get("direction") not in ("LONG", "SHORT")
            or record.get("exitReason") not in reasons
            or not isinstance(record.get("signalKind"), str)
            or not record["signalKind"]
            or not all(positive(record.get(k))
                       for k in ("entryAt","exitAt","entrySourceAt","exitSourceAt"))
            or not finite(record.get("modelNetEur"))
            or record["exitAt"] < record["entryAt"]
            or record["exitSourceAt"] < record["entrySourceAt"]
            or record.get("brokerFillVerified") is not False
            or record.get("productProfitVerified") is not False):
        return None
    return dict(direction=record["direction"],
                signalKind=record["signalKind"],
                signalKey=(record.get("signalKey") if
                           isinstance(record.get("signalKey"), str) else None),
                assumedRoundtripCostEur=(
                    round(record["assumedRoundtripCostEur"], 2)
                    if finite(record.get("assumedRoundtripCostEur")) and
                    record["assumedRoundtripCostEur"] >= 0 else None),
                exitReason=record["exitReason"],
                entryAt=record["entryAt"],exitAt=record["exitAt"],
                entrySourceAt=record["entrySourceAt"],
                exitSourceAt=record["exitSourceAt"],
                modelNetAfterAssumedCostsEur=round(record["modelNetEur"],2),
                currentEpochOnly=True,spotProxyOnly=True,
                productProfitVerified=False,brokerFillVerified=False)


def _ema_opportunity_history_evidence(account):
    """Handle legacy first-epoch rows without inventing missing trade history.

    Early live EMA accounts were created before the explicit completion flag
    existed. Their intact first epoch is a supported legacy basis, not a claim
    of cross-epoch or complete issuer trade evidence.
    """
    flag = account.get("opportunityHistoryComplete")
    if flag is True:
        return dict(complete=True, basis="explicit-recorded-flag")
    if "opportunityHistoryComplete" in account:
        return dict(complete=False, basis="explicit-incomplete-or-invalid")
    intact = (account.get("priorEpochs") == 0 and account.get("epoch") == 1)
    return dict(complete=bool(intact),
                basis=("legacy-uninterrupted-first-epoch" if intact
                       else "legacy-epoch-not-proven"))

def ema_distance_comparison(state):
    """Read-only, bounded prospective A/B/C evidence; never select a winner.

    Equal start and an identical open paper entry can be observed, but do not
    establish paired COMPLETE trade histories, KO performance, or causality.
    """
    names = NEW_EMA_COMPARISON_PROFILES
    base = dict(status="unavailable", profiles=list(names), readOnly=True,
                realOrders=False, brokerFillsVerified=False,
                productNetVerified=False, strategyWinnerConfirmed=False,
                historicalTradePairingVerified=False,
                automaticallyChangeEntryPolicy=False,
                requiredCompletedCasesPerArm=EMA_MIN_COMPLETE_CASES_FOR_REVIEW)
    if (isinstance(state, dict) and
            state.get("emaForwardAuditError") == "optional-forward-review-unavailable"):
        return dict(base, status="unavailable-forward-audit-error",
                    reasonCodes=["optional-forward-review-unavailable"])
    accounts = state.get("accounts") if isinstance(state, dict) else None
    if not isinstance(accounts, dict):
        return dict(base, reasonCodes=["paper-state-unavailable"])
    missing = [name for name in names if not isinstance(accounts.get(name), dict)]
    if missing:
        return dict(base, status="awaiting-all-prospective-arms",
                    missingProfiles=missing, reasonCodes=["new-arm-not-started"])
    arms = [accounts[name] for name in names]
    starts = [a.get("startedAt") for a in arms]
    same_start = (all(positive(t) for t in starts) and len(set(starts)) == 1)
    same_capital = all(a.get("initialEur") == 1000.0 for a in arms)
    no_reset = all(a.get("priorEpochs") == 0 and a.get("epoch") == 1
                   for a in arms)
    no_gaps = all(
        a.get("inconclusive") == 0 and
        (not isinstance(a.get("position"), dict) or
         a["position"].get("unresolved") is not True)
        for a in arms)
    history_evidence = [_ema_opportunity_history_evidence(a) for a in arms]
    histories_complete = all(e["complete"] for e in history_evidence)
    internally_consistent_counts = all(
        all(type(a.get(k)) is int and a[k] >= 0
            for k in ("entries", "exits", "wins", "losses", "opportunities"))
        and a["entries"] >= a["exits"]
        and a["opportunities"] >= a["entries"]
        and a["wins"] + a["losses"] == a["exits"]
        for a in arms)
    minimum_exits = all(type(a.get("exits")) is int and
                        a["exits"] >= EMA_MIN_COMPLETE_CASES_FOR_REVIEW
                        for a in arms)
    forward = [_ema_forward_report(a) for a in arms]
    forward_present = all(isinstance(f, dict) for f in forward)
    forward_starts_match = (forward_present and len({
        f["startedAt"] for f in forward}) == 1)
    forward_uninterrupted = (forward_present and all(
        f["interrupted"] is False for f in forward))
    forward_complete = (forward_present and all(
        f["qualifiedClosedCases"] >= EMA_MIN_COMPLETE_CASES_FOR_REVIEW
        for f in forward))
    same_forward_capital = (forward_present and len({
        f["startBalanceEur"] for f in forward}) == 1)
    # Compare only the current open positions. Identical entry tuples do NOT
    # imply historical pairing or make an unpriced product return executable.
    positions = [a.get("position") for a in arms]
    keys = ("direction", "signalKind", "enteredAt", "entrySourceAt",
            "entrySpot", "allocatedEur", "risk", "stop", "target")
    valid_open = all(
        isinstance(p, dict) and p.get("unresolved") is not True
        and p.get("direction") in ("LONG", "SHORT")
        and isinstance(p.get("signalKind"), str) and bool(p["signalKind"])
        and all(positive(p.get(k)) for k in keys[2:])
        and positive(a.get("startedAt"))
        and p["entrySourceAt"] > a["startedAt"]
        for a,p in zip(arms,positions))
    same_current_entry = (valid_open and len({
        tuple(p[k] for k in keys) for p in positions}) == 1)
    reasons = []
    if not same_start: reasons.append("different-or-missing-start-times")
    if not same_capital: reasons.append("different-initial-capital")
    if not minimum_exits: reasons.append("insufficient-closed-paper-cases")
    if not forward_present: reasons.append("forward-validation-not-started")
    elif not forward_starts_match: reasons.append("different-forward-validation-starts")
    if forward_present and not forward_uninterrupted:
        reasons.append("forward-validation-interrupted")
    if forward_present and not forward_complete:
        reasons.append("insufficient-prospective-closed-cases")
    if not internally_consistent_counts:
        reasons.append("inconsistent-paper-trade-counts")
    if not same_current_entry:
        reasons.append("currently-unpaired-or-no-open-entry")
    reason_common = ("no-verified-issuer-bid-ask-and-ko",
                     "no-complete-paired-trade-history")
    summaries=[]
    for name, a, history in zip(names, arms, history_evidence):
        capital=a.get("initialEur")
        balance=a.get("balanceEur")
        can_value=(positive(capital) and finite(balance) and balance>=0
                   and a.get("priorEpochs")==0)
        marked=a.get("markedEquityEur")
        summaries.append(dict(
            profile=name, startAt=a.get("startedAt"),
            epoch=a.get("epoch"), entries=a.get("entries"),
            closedCases=a.get("exits"), inconclusive=a.get("inconclusive"),
            opportunityHistoryComplete=history["complete"],
            opportunityHistoryEvidenceBasis=history["basis"],
            emaRejectedChecks=a.get("emaRejectedChecks"),
            emaRejectedChecksAreNotUniqueSignals=True,
            hasOpenPosition=bool(a.get("position")),
            forwardReview=_ema_forward_report(a),
            lastCompletedSpotProxyExit=last_completed_spot_proxy_exit(a),
            closedModelNetEur=(round(balance-capital, 2)
                               if can_value else None),
            closedModelReturnPct=(round(100*(balance-capital)/capital, 4)
                                  if can_value else None),
            markedSpotProxyEquityEur=(round(marked, 2)
                                      if can_value and finite(marked)
                                      else None),
            continuousReturnAcrossEpochsVerified=False if not no_reset
                                                    else can_value,
            productProfitVerified=False, brokerFillVerified=False))
    # Legacy opportunity counts may remain permanently incomplete after an
    # older schema migration. They stay a visible caveat, but only NEW,
    # original-spot closed cases can qualify this descriptive review.
    review_ready=(same_start and same_capital
                  and internally_consistent_counts and minimum_exits
                  and forward_starts_match and forward_uninterrupted
                  and forward_complete)
    legacy_caveats = (
        ([] if histories_complete else ["incomplete-legacy-opportunity-history"])
        + ([] if no_reset else ["legacy-epoch-restart"])
        + ([] if no_gaps else ["preexisting-unresolved-observations"])
        + ([] if not forward_present or same_forward_capital else
           ["different-forward-start-balances"]))
    return dict(base, status=("descriptive-review-required" if review_ready
                              else "collecting"),
                commonStartAt=starts[0] if same_start else None,
                sameStartVerified=bool(same_start),
                equalInitialCapitalVerified=bool(same_capital),
                continuousForwardEpochs=bool(no_reset),
                allOriginalObservationOutcomesKnown=bool(no_gaps),
                legacyOpportunityHistoryComplete=bool(histories_complete),
                legacyHistoryCaveats=legacy_caveats,
                sameForwardStartingBalance=bool(same_forward_capital),
                prospectiveValidationStartAt=(forward[0]["startedAt"]
                    if forward_starts_match else None),
                prospectiveValidationComplete=bool(forward_complete and
                    forward_uninterrupted and forward_starts_match),
                currentOpenEntryMatched=bool(same_current_entry),
                currentOpenEntryApplicable=bool(valid_open),
                descriptiveReviewReady=bool(review_ready),
                reasonCodes=reasons+list(reason_common), accounts=summaries,
                note=("Only ORIGINAL new spot-proxy exits after the next "
                      "deployment count toward descriptive review. Older "
                      "unpriced gap epochs and unequal forward-start balances "
                      "remain visible, not silently combined into one return. "
                      "No verified issuer product result or causal winner; "
                      "no automatic strategy selection."))


def init(conn):
    conn.execute("""CREATE TABLE IF NOT EXISTS bob_independent_intraday_paper
        (id TEXT PRIMARY KEY, payload JSONB NOT NULL)""")


def tick(conn,bundle,market,now):
    import paper_checkpoint as checkpoint
    old = checkpoint.locked_checkpoint(conn, checkpoint.INTRADAY, VERSION)
    state = advance(old if old is not None else seed(now), bundle, market, now)
    checkpoint.store(conn, checkpoint.INTRADAY, VERSION, old, state)
    return old, state, now, None



def _minute_quality_diagnostic(bundle, now):
    """Bounded, sanitized classification of failed ORIGINAL minute validation.

    Inspection only: this does not remove a candle, choose an alternate source,
    estimate a price, or change minute_history() admission and trade guards.
    """
    raw=(((bundle or {}).get("history") or {}).get("bars_by_tf") or {}).get("1m")
    codes={
        "duplicate-original-minute":0,
        "estimated-minute":0,
        "instrument-not-xauusd":0,
        "provider-not-closed":0,
        "malformed-original-ohlc":0,
        "misaligned-minute-clock":0,
    }
    if not isinstance(raw,list):
        return dict(status="inspection-only",reasonCodes={"minute-source-missing":1},
                    inspectedOriginalWindowMinutes=120,validDistinctMinutes=0,
                    missingMinutes=120,tradeRulesChanged=False,
                    originalPriceRecovered=False,sourceValuesExposed=False)
    if not finite(now) or now<=0:
        return dict(status="inspection-only",reasonCodes={"invalid-check-clock":1},
                    inspectedOriginalWindowMinutes=120,validDistinctMinutes=0,
                    missingMinutes=None,tradeRulesChanged=False,
                    originalPriceRecovered=False,sourceValuesExposed=False)
    end=int(now//MINUTE)*MINUTE
    start=end-120*MINUTE
    by_time=set()
    sources=set()
    for bar in raw:
        if not isinstance(bar,dict) or not finite(bar.get("openTime")):
            continue
        at=bar["openTime"]
        if not start<=at<end:
            continue
        if at in by_time:
            codes["duplicate-original-minute"]+=1
        by_time.add(at)
        if at%MINUTE:
            codes["misaligned-minute-clock"]+=1
        if bar.get("estimated") is True:
            codes["estimated-minute"]+=1
        if bar.get("instrument")!="XAU/USD":
            codes["instrument-not-xauusd"]+=1
        if bar.get("isOpen") is not False or bar.get("providerIsOpen") is True:
            codes["provider-not-closed"]+=1
        fields=("open","high","low","close")
        if (not all(positive(bar.get(k)) for k in fields)
            or not (positive(bar.get("high")) and positive(bar.get("low"))
                and bar["low"]<=min(bar.get("open",0),bar.get("close",0))
                <=max(bar.get("open",0),bar.get("close",0))<=bar["high"])):
            codes["malformed-original-ohlc"]+=1
        if isinstance(bar.get("source"),str) and bar["source"]:
            sources.add(bar["source"])
        else:
            codes["minute-source-identity-missing"] = (
                codes.get("minute-source-identity-missing",0)+1)
    valid_times=sum(int(start<=at<end and at%MINUTE==0) for at in by_time)
    if len(sources)>1:
        codes["mixed-original-sources"]=len(sources)
    found={k:v for k,v in codes.items() if v}
    missing=max(0,120-valid_times)
    if missing:
        found["missing-original-minutes"]=missing
    return dict(status="inspection-only",
                reasonCodes=found or {"reason-not-classified":1},
                inspectedOriginalWindowMinutes=120,
                validDistinctMinutes=valid_times,missingMinutes=missing,
                tradeRulesChanged=False,originalPriceRecovered=False,
                sourceValuesExposed=False)



def _sample_minute_source_health(state,bundle,now,signal_context=None):
    """Sample strict ORIGINAL 120m input once/minute, including open positions.

    This is read-only diagnostic work over ALREADY loaded candles. The real
    validator stays the sole source of truth; its output is never replaced by
    this classifier, and no position/trade/price is changed.
    """
    old=state.get("originalMinuteSourceAudit")
    last=old.get("checkedAt") if isinstance(old,dict) else None
    if finite(last) and now-last<SOURCE_AUDIT_CADENCE_MS:
        return
    bars,reason=_original_minutes(bundle,now,signal_context)
    if bars:
        providers={b.get("source") for b in bars}
        if len(providers)!=1 or not next(iter(providers)):
            reason="original-minute-source-unverified"
    elif reason is None:
        reason="no-original-1m"
    # Never display arbitrary provider error text. Fixed codes only.
    supported=("minute-evidence-invalid","minute-history-gap",
               "mixed-minute-sources","original-minute-source-unverified",
               "no-original-1m")
    code=(reason if reason in supported else
          "valid-120-original-minutes" if bars else "other-input-unavailable")
    failed=code!="valid-120-original-minutes"
    diag=(_minute_quality_diagnostic(bundle,now) if failed else None)
    checks=min(MAX_SOURCE_AUDIT_COUNT,(old.get("checks",0) if
                isinstance(old,dict) else 0)+1)
    failures=min(MAX_SOURCE_AUDIT_COUNT,(old.get("failedChecks",0) if
                  isinstance(old,dict) else 0)+int(failed))
    state["originalMinuteSourceAudit"]=dict(
        status=("invalid-original-1m" if failed else "valid-original-1m"),
        checkedAt=now,validatorCode=code,
        reasonCodes=(diag.get("reasonCodes") if diag else {}),
        inspectedWindowMinutes=120,
        distinctMinutes=(diag.get("validDistinctMinutes") if diag else 120),
        missingOriginalMinutes=(diag.get("missingMinutes") if diag else 0),
        checks=checks,failedChecks=failures,
        lastFailureAt=(now if failed else old.get("lastFailureAt")
                       if isinstance(old,dict) else None),
        lastSuccessfulAt=(now if not failed else old.get("lastSuccessfulAt")
                          if isinstance(old,dict) else None),
        readOnly=True,tradeRulesChanged=False,
        originalDataReconstructed=False,
        brokerFillVerified=False,productProfitVerified=False)


def _ema_paired_model_outcomes(state):
    """Strict read-only EMA A/B/C paired sample. Unknown old IDs stay unknown."""
    accounts=(state or {}).get("accounts") or {}
    names=NEW_EMA_COMPARISON_PROFILES
    indexed={}
    rows=[]
    for name in names:
        a=accounts.get(name)
        if not isinstance(a,dict):
            return dict(status="awaiting-all-ema-accounts",readOnly=True,
                        modelOnly=True,realOrders=False,
                        strategyWinnerConfirmed=False,productNetVerified=False,
                        pairedClosedCases=0)
        matched={}
        ignored=0
        for event in (a.get("recent") or [])[-EMA_PAIRED_SAMPLE_LIMIT:]:
            if not isinstance(event,dict):
                ignored+=1
                continue
            key=event.get("signalKey")
            entry=event.get("entrySourceAt")
            exit_at=event.get("exitSourceAt")
            net=event.get("modelNetEur")
            if (not isinstance(key,str) or not key or not finite(entry)
                    or not finite(exit_at) or exit_at<=entry or not finite(net)
                    or event.get("spotProxyOnly") is not True
                    or event.get("productProfitVerified") is not False
                    or event.get("brokerFillVerified") is not False):
                ignored+=1
                continue
            matched[(key,entry,exit_at)]=net
        indexed[name]=matched
        rows.append(dict(profile=name,emaPolicy=PROFILES[name]["emaPolicy"],
            accountStartedAt=a.get("startedAt"),
            completedAcrossEpochs=a.get("archivedExits",0)+a.get("exits",0),
            eligibleRecentClosedCases=len(matched),
            legacyOrUnverifiedRecentCases=ignored,
            emaRejectedChecks=a.get("emaRejectedChecks",0),
            emaRejectionUnit="checks-not-distinct-trades",
            inconclusiveAcrossEpochs=(a.get("archivedInconclusive",0)
                                      +a.get("inconclusive",0))))
    common=set.intersection(*(set(indexed[n]) for n in names))
    common=sorted(common,key=lambda k:(k[2],k[1],k[0]))[-EMA_PAIRED_SAMPLE_LIMIT:]
    paired=[dict(signalKey=k[0],entrySourceAt=k[1],exitSourceAt=k[2],
                 costAssumedNetModelEur={n:round(indexed[n][k],4) for n in names})
            for k in common]
    net={n:round(sum(row["costAssumedNetModelEur"][n] for row in paired),4)
         for n in names}
    starts=[accounts[n].get("startedAt") for n in names]
    common_clock=len(set(starts))==1 and all(finite(x) for x in starts)
    return dict(status=("paired-observations-limited" if paired
                        else "awaiting-identical-original-closed-cases"),
        readOnly=True,modelOnly=True,realOrders=False,productNetVerified=False,
        brokerFillVerified=False,strategyWinnerConfirmed=False,
        commonStartTimeVerified=common_clock,
        commonStartAt=starts[0] if common_clock else None,
        profiles=rows,pairedClosedCases=len(paired),pairedCases=paired,
        pairedSampleLimit=EMA_PAIRED_SAMPLE_LIMIT,
        pairedCostAssumedNetEur=net,
        differenceVsFixed1p5AtrEur={
            n:round(net[n]-net["ema_fixedatr1000"],4) for n in names},
        retainedRecentCasesOnly=True,completeHistoricCoverage=False,
        note=("Gleiche prospektive Original-Signal-ID, Entry- und Exit-Quellzeit "
              "für alle drei EMA-Varianten erforderlich. Nur letzte acht "
              "beobachtete, kostengewichtete Modellschlüsse; ältere Fälle ohne "
              "Signal-ID und alle Datenlücken bleiben ungeklärt. Keine "
              "Emittenten-Nettoerträge oder handelbaren DEGIRO-Orders."))


def report(conn):
    import paper_checkpoint as checkpoint
    row=conn.execute(checkpoint.read_sql(checkpoint.INTRADAY),
                     (VERSION,)).fetchone()
    if not row:
        return dict(status="awaiting-first-live-check",readOnly=True,
                    realOrders=False,productProfitVerified=False,accounts=[])
    s=row[0]
    out=[]
    for name,policy in PROFILES.items():
        a=s["accounts"].get(name)
        if not a:
            continue  # Old v1 payload before first upgraded live tick.
        bal=a["balanceEur"]
        unknown_risk, unknown_complete = _archived_unknown_risk(a)
        opportunity_complete = a.get(
            "opportunityHistoryComplete", a.get("priorEpochs", 0) == 0)
        out.append(dict(profile=name,referenceAccount=policy["reference"],
            label=policy["title"],initialEur=a["initialEur"],
            accountStartedAt=a.get("startedAt", s["startedAt"]),
            emaPolicy=policy.get("emaPolicy"),
            emaRejectedChecks=a.get("emaRejectedChecks", 0),
            entryGateAudit=_gate_report(a.get("gateAudit")),
            lastCompletedSpotProxyExit=last_completed_spot_proxy_exit(a),
            closedModelBalanceEur=round(bal,2),
            modelProfitEur=round(bal-a["initialEur"],2),
            markedSpotProxyEquityEur=(round(a["markedEquityEur"],2)
                if finite(a["markedEquityEur"]) else None),
            entries=a.get("archivedEntries",0)+a["entries"],
            exits=a.get("archivedExits",0)+a["exits"],
            wins=a.get("archivedWins",0)+a["wins"],
            losses=a.get("archivedLosses",0)+a["losses"],
            inconclusive=a.get("archivedInconclusive",0)+a["inconclusive"],
            opportunities=a.get("archivedOpportunities",0)+a["opportunities"],
            opportunitiesComplete=bool(opportunity_complete),
            opportunitiesLowerBound=not opportunity_complete,
            positionOpen=bool(a["position"]),
            currentEpoch=a.get("epoch",1),priorEpochs=a.get("priorEpochs",0),
            currentEpochEntries=a["entries"],currentEpochExits=a["exits"],
            currentEpochOpportunities=a["opportunities"],
            archivedKnownClosedModelNetEur=round(a.get("archivedKnownModelNetEur",0),2),
            knownClosedNetSumAcrossIndependentEpochsEur=round(
                a.get("archivedKnownModelNetEur",0)+bal-a["initialEur"],2),
            unknownPriorCapitalAtRiskEur=round(unknown_risk,2),
            unknownPriorCapitalAtRiskComplete=bool(unknown_complete),
            knownNetSumIsNotContinuousAccountReturn=True,
            priorUnknownPositionOutcomesNotPriced=True,
            archivedEpochsRecent=a.get("archivedRecent",[]),
            capitalResetIsNewIndependentPaperEpoch=a.get("priorEpochs",0)>0,
            acrossEpochReturnVerified=a.get("priorEpochs",0)==0,
            unresolvedPosition=bool((a["position"] or {}).get("unresolved")),
            currentUnresolvedGapObservation=(
                (a["position"] or {}).get("gapObservation")
                if (a["position"] or {}).get("unresolved") is True
                else None),
            lastWait=a["lastWait"],lastObservedAt=a["lastObservedAt"],
            minuteQualityGateCurrentlyFailed=a["lastWait"] in
                ("minute-evidence-invalid","minute-history-gap",
                 "mixed-minute-sources"),
            lastMinuteEvidenceQuality=a.get("lastMinuteEvidenceQuality"),
            modelOnly=True,realOrders=False,productProfitVerified=False,
            brokerFillVerified=False))
    return dict(status="observed",version=VERSION,checkedAt=s["checkedAt"],
        startedAt=s["startedAt"],readOnly=True,realOrders=False,
        accountCount=len(out),accounts=out,
        originalMinuteSourceAudit=s.get("originalMinuteSourceAudit"),
        emaPairedComparison=_ema_paired_model_outcomes(s),
        emaPairedForwardCohort=(dict(
            paired_cohort.report(s),
            status="unavailable-optional-pairing-error")
            if s.get("emaPairAuditError") == "optional-forward-pairing-unavailable"
            else paired_cohort.report(s)),
        emaDistanceComparison=ema_distance_comparison(s),
        riskBudgetStudy=dict(_risk_study_report(s.get("riskBudgetStudy")),
            status="unavailable-optional-study-error")
            if s.get("riskBudgetStudyError") else _risk_study_report(s.get("riskBudgetStudy")),
        productProfitVerified=False,
        brokerFillVerified=False,strategyWinnerConfirmed=False,
        missingProductQuoteAndKoProofNotWaived=True,
        safetyPolicy=dict(originalSpotRequired=True,
            quotedIssuerProductVerified=False, actualKoGapVerified=False,
            paperStopRiskBudgetPct=100*RISK_BUDGET,
            paperDayLossLimitPct=100*DAILY_LOSS_CAP,
            modelRoundTripVariableCostPct=100*VARIABLE_ROUND_TRIP_COST,
            modelRoundTripFixedCostEur=FIXED_ROUND_TRIP_COST_EUR,
            maxHoldMinutes=MAX_HOLD_MINUTES, modelOnly=True,
            noOrders=True, unknownGapNotSettled=True,
            perEpochRiskLimitsCannotProveContinuousAccountRiskAfterReset=True),
        note=NOTE)
