"""Read-only DEGIRO execution research, never an order or account permission.

These evaluations use only explicitly supplied observations. They do not
query DEGIRO, turn displayed prices into executable quotes, submit orders,
change risk gates or alter paper ledgers.
"""
from datetime import datetime, timedelta, timezone
from decimal import Decimal, InvalidOperation
import re

ISIN_PATTERN = re.compile(r"^[A-Z]{2}[A-Z0-9]{9}[0-9]$")
QUOTE_MAX_AGE = 90
TERMINAL = {"CANCELLED", "EXPIRED", "REJECTED"}
EVENT_SOURCES = {"owner-reviewed-degiro-order", "broker-execution-receipt"}


def _decimal(value):
    if isinstance(value, bool) or value is None:
        return None
    if not isinstance(value, (str, int, float, Decimal)):
        return None
    try:
        number = Decimal(str(value))
        return number if number.is_finite() else None
    except (InvalidOperation, ValueError):
        return None


def _positive(value):
    value = _decimal(value)
    return value if value is not None and value > 0 else None


def _clock(value):
    if not isinstance(value, str):
        return None
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None
    return parsed.astimezone(timezone.utc) if parsed.tzinfo else None


def _fresh(value, now):
    clock = _clock(value)
    return clock is not None and 0 <= (now-clock).total_seconds() <= QUOTE_MAX_AGE


def listing_venues(products, isin, generation=None):
    """Group only *observed* listings of the same ISIN; never infer preferred.

    A preferred venue is counted only when a user-reviewed observation
    explicitly confirms it for the current list generation.
    """
    if not isinstance(isin, str) or not ISIN_PATTERN.fullmatch(isin):
        return {"state": "UNKNOWN", "venues": [], "preferredVenue": None,
                "listingConfirmed": False, "executionConfirmed": False}
    rows = [p for p in products[:50] if isinstance(p, dict) and p.get("isin") == isin] if isinstance(products, list) else []
    venues, preferred = [], []
    for p in rows:
        evidence = p.get("brokerVenueEvidence") or {}
        evidence = evidence if isinstance(evidence, dict) else {}
        raw = evidence.get("venue") or p.get("venue")
        venue = raw.strip()[:72] if isinstance(raw, str) else ""
        if not venue:
            continue
        if venue not in venues:
            venues.append(venue)
        # A list row's 'preferred' flag alone does not prove an app selection.
        if (p.get("preferredVenueObserved") is True and evidence.get("listingConfirmed") is True
                and evidence.get("executionConfirmed") is False
                and generation and evidence.get("listUploadedAt") == generation
                and evidence.get("isin") == isin):
            preferred.append(venue)
    preferred = list(dict.fromkeys(preferred))
    return {"state": ("MULTIPLE_LISTINGS" if len(venues)>1 else
                      "ONE_VENUE_OBSERVED" if venues else "VENUE_UNCONFIRMED"),
            "venues": venues, "sameIsinRows": len(rows),
            "preferredVenue": preferred[0] if len(preferred)==1 else None,
            "preferredConflicted": len(preferred)>1,
            "listingConfirmed": any((p.get("isinConfirmed") is True
                                     or (isinstance(p.get("brokerVenueEvidence"), dict)
                                         and p["brokerVenueEvidence"].get("listingConfirmed") is True))
                                    for p in rows),
            "executionConfirmed": False}


def stop_execution_scenario(*, stop_price, stop_kind="STOP_LOSS", trigger_basis=None,
                            side="SELL", last=None, bid=None, ask=None,
                            last_at=None, bid_at=None, ask_at=None,
                            stop_limit=None, market_open=None, maker_visible=None,
                            now=None):
    """Separates stop trigger, release and indicative quote; NEVER fabricates fill.

    DEGIRO can trigger on LAST, BID or ASK depending on product/venue.
    Without a documented rule it is incorrect to choose one automatically.
    """
    now = now or datetime.now(timezone.utc)
    if now.tzinfo is None:
        raise ValueError("Zeit muss eine Zeitzone haben")
    base = {"state": "UNDETERMINED", "stopTriggered": False,
            "orderReleased": False, "brokerFilled": False,
            "indicativeExitPrice": None, "triggerBasis": trigger_basis,
            "mode": "OFFLINE_RESEARCH"}
    threshold = _positive(stop_price)
    if threshold is None or side not in ("SELL", "BUY") or stop_kind not in ("STOP_LOSS", "STOP_LIMIT"):
        return dict(base, state="INVALID_INPUT")
    if trigger_basis not in ("LAST", "BID", "ASK"):
        return dict(base, state="TRIGGER_RULE_UNKNOWN")
    price_map = {"LAST": (last, last_at), "BID": (bid, bid_at), "ASK": (ask, ask_at)}
    raw, at = price_map[trigger_basis]
    observed = _positive(raw)
    if observed is None or not _fresh(at, now):
        return dict(base, state="TRIGGER_PRICE_MISSING_OR_STALE")
    triggered = observed <= threshold if side == "SELL" else observed >= threshold
    if not triggered:
        return dict(base, state="NOT_TRIGGERED", triggerObservedAt=at)
    base.update(stopTriggered=True, triggerObservedAt=at)
    if market_open is not True:
        return dict(base, state="MARKET_OPEN_UNCONFIRMED")
    if maker_visible is not True:
        return dict(base, state="MARKET_MAKER_QUOTE_UNCONFIRMED")
    market_price, market_at = (bid, bid_at) if side == "SELL" else (ask, ask_at)
    market_price = _positive(market_price)
    if market_price is None or not _fresh(market_at, now):
        return dict(base, state="NO_CURRENT_EXIT_QUOTE")
    if stop_kind == "STOP_LIMIT":
        limit = _positive(stop_limit)
        if limit is None:
            return dict(base, state="STOP_LIMIT_MISSING")
        marketable = market_price >= limit if side == "SELL" else market_price <= limit
        if not marketable:
            return dict(base, state="LIMIT_NOT_MARKETABLE")
    # The order may be released, rejected or delayed by the broker. Observing
    # a bid/ask is not evidence of a fill or even a submitted order.
    return dict(base, state="TRIGGERED_INDICATIVE_EXIT", orderReleased=False,
                indicativeExitPrice=float(market_price), indicativeExitAt=market_at)


def order_rule_review(*, price, quantity, side="BUY", rules=None, available_cash=None):
    """Validate disclosed tick/lot/price-band terms, never assume missing terms."""
    reasons, unknown = [], []
    p, n = _positive(price), _positive(quantity)
    if side not in ("BUY", "SELL") or p is None or n is None or n != n.to_integral_value():
        return {"state": "INVALID", "reasons": ["Ungültiger Preis, Stückzahl oder Seite"],
                "unknown": [], "tradeApproved": False}
    if not isinstance(rules, dict) or rules.get("observedForOrder") is not True:
        return {"state": "UNVERIFIED", "reasons": [], "unknown": ["Originale DEGIRO-Orderregeln fehlen"],
                "tradeApproved": False}
    if rules.get("side") not in (None, side):
        reasons.append("Orderseite widerspricht den beobachteten Regeln")
    for key, name in (("tickSize", "Preisraster"), ("lotSize", "Stückelung")):
        value = _positive(rules.get(key))
        if value is None:
            unknown.append(name+" unbekannt")
            continue
        check = p if key == "tickSize" else n
        if check % value != 0:
            reasons.append(name+" verletzt")
    for key, relation, label in (("minPrice", p.__lt__, "Preis unter Minimum"),
                                 ("maxPrice", p.__gt__, "Preis über Maximum")):
        v = _positive(rules.get(key))
        if v is not None and relation(v):
            reasons.append(label)
    if side == "BUY":
        cash = _positive(available_cash)
        if cash is None:
            unknown.append("Finanzrahmen unbekannt")
        elif p*n > cash:
            reasons.append("Kaufwert über dokumentiertem Finanzrahmen (ohne Gebühren)")
    if rules.get("marketOpen") is False:
        reasons.append("Handelsplatz laut Beobachtung geschlossen")
    elif rules.get("marketOpen") is not True:
        unknown.append("Handelsplatzstatus unbestätigt")
    return {"state": "INVALID" if reasons else "UNVERIFIED" if unknown else "MATCHES_KNOWN_RULES",
            "reasons": reasons, "unknown": unknown,
            "tradeApproved": False, "brokerAccepted": False}


def order_lifecycle(*, order_id, requested_quantity, events):
    """Verified-order-event reducer, no live broker status inference.

    Fill IDs are idempotent, conflicting duplicates block projection.
    Submission is not execution; terminal status does not cancel prior fills.
    """
    quantity = _positive(requested_quantity)
    base = {"state": "UNVERIFIED", "filledQuantity": 0,
            "remainingQuantity": None, "executionConfirmed": False}
    if not isinstance(order_id, str) or not order_id.strip() or quantity is None or quantity != quantity.to_integral_value():
        return dict(base, state="INVALID_INPUT")
    if not isinstance(events, list):
        return base
    fills = {}
    status, conflict = None, False
    for event in events[:500]:
        if not isinstance(event, dict) or event.get("orderId") != order_id:
            continue
        if event.get("sourceKind") not in EVENT_SOURCES or _clock(event.get("originalAt")) is None:
            continue
        kind = event.get("kind")
        if kind == "FILL":
            fid, amount = event.get("fillId"), _positive(event.get("quantity"))
            if not isinstance(fid, str) or not fid or amount is None or amount != amount.to_integral_value():
                conflict = True
                continue
            if fid in fills and fills[fid][0] != amount:
                conflict = True
            elif fid in fills:
                # An identical official receipt upgrades a previously reviewed
                # screenshot without double-counting the same fill.
                if event["sourceKind"] == "broker-execution-receipt":
                    fills[fid] = (amount, True)
            else:
                fills[fid] = (amount, event["sourceKind"] == "broker-execution-receipt")
        elif kind in ("OPEN", "PARTIAL", "FILLED", "REJECTED", "CANCELLED", "EXPIRED"):
            status = kind
    filled = sum((value[0] for value in fills.values()), Decimal(0))
    official = bool(fills) and all(value[1] for value in fills.values())
    if filled > quantity:
        conflict = True
    if status == "FILLED" and filled != quantity:
        conflict = True
    if status == "REJECTED" and filled:
        conflict = True
    if conflict:
        return dict(base, state="EVIDENCE_CONFLICT")
    remaining = quantity-filled
    state = (("FILLED" if official else "FULLY_OBSERVED_NOT_CONFIRMED") if filled == quantity else
             "PARTIAL_TERMINAL" if filled and status in TERMINAL else
             "PARTIAL_OPEN_OR_UNKNOWN" if filled else
             status if status else "UNVERIFIED")
    return dict(base, state=state, filledQuantity=int(filled),
                remainingQuantity=int(remaining), executionConfirmed=bool(filled) and official,
                fullyFilled=filled==quantity, brokerOrderSubmitted=status is not None or bool(filled))


def knockout_settlement(*, issuer_terminated=False, knockout_at=None,
                        residual_amount=None, residual_currency=None,
                        cash_booking=None):
    """Residual cash is unknown until issuer/statement evidence confirms it."""
    base = {"state": "NOT_TERMINATED_OR_UNCONFIRMED", "residualKnown": False,
            "cashSettled": False, "expectedAmount": None, "reviewAfter": None}
    if issuer_terminated is not True:
        return base
    at = _clock(knockout_at)
    if at:
        cursor = at.date()
        for _ in range(5):
            cursor += timedelta(days=1)
            while cursor.weekday() >= 5:
                cursor += timedelta(days=1)
        base["reviewAfter"] = cursor.isoformat()  # Holidays not evaluated.
    residual = _decimal(residual_amount)
    currency_ok = residual_currency in ("EUR", "CHF")
    if residual is not None and residual >= 0 and currency_ok:
        base.update(residualKnown=True, expectedAmount=float(residual),
                    currency=residual_currency)
    state = "RESIDUAL_AMOUNT_KNOWN" if base["residualKnown"] else "RESIDUAL_UNKNOWN"
    if isinstance(cash_booking, dict) and cash_booking.get("sourceKind") == "owner-reviewed-cash-statement":
        paid = _decimal(cash_booking.get("amount"))
        if (base["residualKnown"] and paid == residual and
                cash_booking.get("currency") == residual_currency and
                _clock(cash_booking.get("bookedAt"))):
            state = "SETTLED_BY_STATEMENT"
            base["cashSettled"] = True
        else:
            state = "BOOKING_REQUIRES_REVIEW"
    return dict(base, state=state, approximateReviewDate=True)


def account_product_permissions(*, product_group, observation=None, now=None):
    """Account-level tests are distinct from ISIN listing and issuer terms."""
    result = {"state": "ACCOUNT_STATUS_UNKNOWN", "tradeApproved": False,
              "listingConfirmed": False, "scope": product_group}
    if product_group not in ("TURBO", "KNOCK_OUT", "WARRANT", "MINI_FUTURE"):
        return result
    if not isinstance(observation, dict) or observation.get("sourceKind") != "owner-reviewed-account-screen":
        return result
    observed_at = _clock(observation.get("observedAt"))
    now = now or datetime.now(timezone.utc)
    if now.tzinfo is None:
        raise ValueError("Zeit muss eine Zeitzone haben")
    if observation.get("productGroup") != product_group or observed_at is None:
        return result
    if not 0 <= (now-observed_at).total_seconds() <= 24*3600:
        return dict(result, state="ACCOUNT_STATUS_STALE")
    if observation.get("enabled") is False or observation.get("testResult") == "FAILED":
        return dict(result, state="ACCOUNT_REVIEW_REQUIRED")
    if observation.get("enabled") is True and observation.get("testResult") == "PASSED":
        return dict(result, state="ACCOUNT_PRECONDITIONS_OBSERVED")
    return result
