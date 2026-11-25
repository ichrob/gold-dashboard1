"""Conservative execution-evidence overlay for *existing* prospective paper results.

This module never changes model P&L, eligibility, entry, exit, stored cash,
risk rules or orders. A paper exit bid is NOT a DEGIRO broker execution.
"""
from datetime import datetime, timezone

from degiro_execution_research import stop_execution_scenario

VERSION = "paper-execution-evidence-v1"
EXIT_KINDS = frozenset((
    "stop", "time-exit", "ko-safety-exit", "target", "target-partial",
    "deferred-sale", "manual", "trend-reversal", "product-ended",
))


def _positive(v):
    return type(v) in (int, float) and v > 0 and v < float("inf")


def _iso_clock(raw):
    """Accept original paper timestamps (ms or aware ISO), never invent a time."""
    if type(raw) in (int, float) and 1_600_000_000_000 <= raw <= 4_100_000_000_000:
        return datetime.fromtimestamp(raw / 1000, timezone.utc).isoformat()
    if isinstance(raw, str):
        try:
            dt = datetime.fromisoformat(raw.replace("Z", "+00:00"))
            return dt.isoformat() if dt.tzinfo else None
        except ValueError:
            return None
    return None


def assess_paper_exit(*, isin, reason, quote, now_ms, stop_unit="USD/oz",
                      model_stop=None, product=None):
    """Add only an evidence classification to an existing model exit.

    stop_unit is the unit of the *model* stop. A Gold/USD stop cannot be
    passed as a product/EUR stop, even if a fresh product bid was observed.
    """
    baseline = {
        "version": VERSION, "state": "MODEL_EXIT_UNVERIFIED",
        "modelExitReason": reason, "paperOnly": True,
        "brokerConnected": False, "brokerOrderSubmitted": False,
        "brokerFillConfirmed": False, "brokerStopTriggered": False,
        "brokerStopRuleConfirmed": False, "estimatedExecutionPrice": None,
        "modelExitBidObserved": False, "modelExitBidAt": None,
        "note": "Simulationsausstieg; kein DEGIRO-Order-/Fill-Nachweis",
    }
    product = product if isinstance(product, dict) else {}
    q = quote if isinstance(quote, dict) else {}
    if not isinstance(isin, str) or not isinstance(reason, str):
        return dict(baseline, state="INVALID_RESEARCH_INPUT")
    if not _positive(now_ms):
        return dict(baseline, state="INVALID_RESEARCH_INPUT")
    now = datetime.fromtimestamp(now_ms / 1000, timezone.utc)
    bid_at = _iso_clock(q.get("bidAt"))
    bid_ok = bool(q.get("isin") == isin and q.get("currency") == "EUR"
                  and _positive(q.get("bid")) and bid_at
                  and 0 <= (now - datetime.fromisoformat(bid_at)).total_seconds() <= 90)
    if bid_ok:
        baseline["modelExitBidObserved"] = True
        baseline["modelExitBidAt"] = bid_at
    if not bid_ok:
        return dict(baseline, state="MODEL_EXIT_BID_NOT_CURRENT")
    if reason != "stop":
        return dict(baseline, state="MODEL_EXIT_PRICE_ONLY")
    if stop_unit != "EUR/product":
        return dict(baseline, state="GOLD_MODEL_STOP_NOT_BROKER_TRIGGER")
    # A prospective study may carry an independent, user-reviewed order-rule
    # observation. This still never proves a submitted or filled stop order.
    rule = product.get("degiroStopRule")
    if not isinstance(rule, dict) or rule.get("sourceKind") != "owner-reviewed-degiro-order":
        return dict(baseline, state="PRODUCT_STOP_RULE_NOT_VERIFIED")
    if rule.get("isin") != isin or rule.get("currency") != "EUR" or rule.get("side") != "SELL":
        return dict(baseline, state="PRODUCT_STOP_RULE_MISMATCH")
    observed_at = _iso_clock(rule.get("observedAt"))
    if not observed_at or not 0 <= (now - datetime.fromisoformat(observed_at)).total_seconds() <= 90:
        return dict(baseline, state="PRODUCT_STOP_RULE_STALE")
    if not _positive(model_stop):
        return dict(baseline, state="PRODUCT_STOP_LEVEL_MISSING")
    result = stop_execution_scenario(
        stop_price=model_stop, stop_kind=rule.get("kind", "STOP_LOSS"),
        trigger_basis=rule.get("triggerBasis"), side="SELL",
        bid=q["bid"], bid_at=bid_at,
        last=rule.get("lastPrice"), last_at=_iso_clock(rule.get("lastAt")),
        ask=q.get("ask"), ask_at=_iso_clock(q.get("askAt")),
        stop_limit=rule.get("stopLimit"),
        market_open=rule.get("marketOpen"),
        maker_visible=rule.get("makerVisible"), now=now,
    )
    return dict(baseline, state="STOP_RESEARCH_"+result["state"],
                brokerStopRuleConfirmed=True,
                triggerObservationState=result["state"],
                # A user screenshot only models a trigger, not a real broker
                # trigger or release even when the price crossed the level.
                brokerStopTriggered=False, brokerFillConfirmed=False)
