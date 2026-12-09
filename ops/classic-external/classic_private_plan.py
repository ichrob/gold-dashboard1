"""Private synchronous entry for the classic models; no network or broker I/O."""
from datetime import datetime
import hashlib
import json
import math
import re
from urllib.parse import urlsplit
from bob_classic_isolated_paper_classic_cloudflare import plan_slot
from bob_classic_isolated_product_quotes import valid_isin
from bob_classic_isolated_sg_quotes import frozen_fx
import bob_classic_isolated_paper_classic_writer as original

# Deliberately closed, non-OTC exchange/source contract. A provider adapter has
# to verify actual original quotes, provenance and rights before any deployment.
# A name, exchange page, screenshot or a fabricated receipt is not that proof.
FIRM_VENUES = {
    "XSTU": ("boerse-stuttgart.de", "www.boerse-stuttgart.de"),
    "XFRA": ("boerse-frankfurt.de", "www.boerse-frankfurt.de"),
}
DIGEST = re.compile(r"[a-f0-9]{64}")
VERSION = re.compile(r"[0-9a-f]{8}-[0-9a-f]{4}-[1-8][0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}")
CLOCK = re.compile(r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d(?:\.\d+)?(?:Z|[+-]\d\d:\d\d)")


def utc_ms(value):
    if not isinstance(value, str) or not CLOCK.fullmatch(value):
        return None
    try:
        return datetime.fromisoformat(value.replace("Z", "+00:00")).timestamp() * 1000
    except (ValueError, OverflowError):
        return None


def positive(value):
    return type(value) in (int, float) and math.isfinite(value) and value > 0


def nonempty(value):
    return isinstance(value, str) and 0 < len(value.strip()) <= 2048 and not any(ord(c) < 32 for c in value)


def source_url(value, venue):
    if not nonempty(value):
        return False
    try:
        url = urlsplit(value)
        return (url.scheme == "https" and url.hostname in FIRM_VENUES.get(venue, ())
                and url.port in (None, 443) and url.username is None and url.password is None)
    except ValueError:
        return False


def excluded_route(q):
    return any(part in " ".join(str(q.get(k, "")) for k in ("source", "venue", "issuerVenue")).lower()
               for part in ("onvista", "swiss dots", "otc"))


def entry_deadline(q, now, isin):
    """Validate the raw *issuer-venue* evidence, not a paper quote projection.

    The pinned private producer must bind this canonical receipt to its actual
    original source response. Bid and ask clocks and the KO condition are
    cross-checked against the untouched raw quote. This is NOT DEGIRO
    execution permission or a broker order endpoint.
    """
    if not isinstance(isin, str) or not valid_isin(isin) or not isinstance(q, dict) or q.get("isin") != isin or excluded_route(q):
        return None
    m, conditions, action = (q.get(k) for k in ("metadata", "conditions", "venueAction"))
    if not all(isinstance(x, dict) for x in (m, conditions, action)):
        return None
    ko = conditions.get("ko")
    venue = q.get("issuerVenue")
    if (not isinstance(ko, dict) or not isinstance(venue, str) or venue not in FIRM_VENUES
            or q.get("venue") != venue or q.get("isExecutableQuote") is not True
            or q.get("degiroExecutable") is not False or q.get("tradeApproved") is not False
            or q.get("found") is not True or q.get("eligible") is not True
            or q.get("marketOpen") is not True or q.get("productVerified") is not True
            or q.get("priceKind") != "issuer-bid-ask" or q.get("currency") != "EUR"
            or any(q.get(k) for k in ("sourceDisabled", "delayed", "estimated", "calculatedProduct",
                                      "researchOnly", "referenceOnly", "paperQuoteAccepted", "paperSelectionOnly"))
            or not nonempty(q.get("source")) or not source_url(q.get("sourceUrl"), venue)
            or type(m.get("status")) is not int or m["status"] != 1 or m.get("tradingHalted")
            or m.get("underlyingType") != "SPOT" or m.get("underlying") != "XAU/USD"
            or m.get("currency") != "EUR" or m.get("direction") not in ("LONG", "SHORT")
            or q.get("direction") != m["direction"]
            or not positive(q.get("bid")) or not positive(q.get("ask")) or q["ask"] < q["bid"]
            or q.get("price") != q["ask"]):
        return None
    clocks = [utc_ms(q.get(k)) for k in ("bidAt", "askAt", "quoteAt")]
    if any(t is None or not 0 <= now-t <= 90000 for t in clocks) or clocks[2] != min(clocks[:2]):
        return None
    ko_at, ko_review = utc_ms(ko.get("at")), utc_ms(ko.get("reviewedAt"))
    day = datetime.fromtimestamp(now / 1000, original.ZONE).strftime("%d.%m.%Y")
    if (not positive(ko.get("value")) or q.get("ko") != ko["value"] or m.get("ko") != ko["value"]
            or ko.get("conditionVerified") is not True or
            any(ko.get(k) for k in ("validityUnconfirmed", "conflict", "revoked", "ocrCorrection"))
            or not nonempty(ko.get("source")) or ko.get("dateText") != day
            or ko_at is None or ko_review is None or not ko_at <= ko_review <= now
            or datetime.fromtimestamp(ko_at/1000, original.ZONE).strftime("%d.%m.%Y") != day
            or not 0 <= now-ko_review < 8*3600000):
        return None
    # The action is a structured original pair receipt, not an audit UI string,
    # a screenshot of a listing, or permission to submit an order.
    linked = dict(kind="original-issuer-firm-pair-v1", action="BID_ASK", state="open",
                  isin=isin, issuerVenue=venue, source=q["source"], sourceUrl=q["sourceUrl"],
                  direction=q["direction"], currency="EUR", bid=q["bid"], ask=q["ask"],
                  bidAt=q["bidAt"], askAt=q["askAt"], quoteAt=q["quoteAt"],
                  ko=ko["value"], koAt=ko["at"], koDate=day,
                  koSource=ko["source"], koReviewedAt=ko["reviewedAt"], realOrders=False)
    if (set(action) != set(linked) | {"originalSha256"} or
            any(type(action.get(k)) is not type(v) or action.get(k) != v for k,v in linked.items())
            or not isinstance(action.get("originalSha256"), str)
            or not DIGEST.fullmatch(action["originalSha256"])):
        return None
    # The existing original planner still owns all ranking/entry/KO/cost rules.
    # Bind the provider and KO maximum ages through the actual commit.
    return min(int(min(clocks)+90000)+1, int(ko_review+8*3600000))


def observed_pair(q, value, now, isin):
    """Original paper-only valuation evidence is never an opening proof."""
    meta, conditions = value.get("metadata") or {}, value.get("conditions") or {}
    ko = conditions.get("ko") or {}
    return (value.get("productVerified") is True and not value.get("sourceDisabled") and
            meta.get("status") == 1 and meta.get("underlyingType") == "SPOT" and
            meta.get("underlying") == "XAU/USD" and not meta.get("tradingHalted") and
            ko.get("conditionVerified") is True and ko.get("validityUnconfirmed") is not True and
            nonempty(ko.get("source")) and
            ko.get("dateText") == datetime.fromtimestamp(now / 1000, original.ZONE).strftime("%d.%m.%Y") and
            original.simulation.finite(ko.get("value")) and
            original.simulation.fresh_quote(q, now, isin) is not None)


def admitted_list(sample, quotes):
    evidence, now = sample.get("productInputEvidence"), sample["now"]
    if not isinstance(evidence, dict) or not isinstance(quotes, dict):
        raise ValueError("original product evidence required")
    listed, admitted = (evidence.get(k) for k in ("listIsins", "entryQuoteIsins"))
    capture = evidence.get("capturedAt")
    uploaded = utc_ms(evidence.get("listUploadedAt"))
    corrected = utc_ms(evidence.get("listCorrectionAt")) if "listCorrectionAt" in evidence else None
    if (type(now) is not int or type(capture) is not int or not 0 <= now-capture < 60000
            or uploaded is None or uploaded > capture or
            ("listCorrectionAt" in evidence and (corrected is None or not uploaded <= corrected <= capture))
            or not isinstance(evidence.get("listSha256"), str) or not DIGEST.fullmatch(evidence["listSha256"])
            or not isinstance(evidence.get("sourceVersion"), str) or not VERSION.fullmatch(evidence["sourceVersion"])
            or not isinstance(listed, list) or not 1 <= len(listed) <= 12
            or any(not isinstance(i, str) or not valid_isin(i) or i not in quotes for i in listed)
            or len(set(listed)) != len(listed) or not isinstance(admitted, list)
            or any(not isinstance(i, str) for i in admitted) or len(set(admitted)) != len(admitted)):
        raise ValueError("invalid original product evidence")
    deadlines = {i: d for i in listed if (d := entry_deadline(quotes[i], now, i)) is not None}
    if set(admitted) != set(deadlines):
        raise ValueError("entry venue evidence mismatch")
    return deadlines


def plan(snapshot, observation_json):
    """Actual Worker entry: recheck raw entry proof before and after the model."""
    if not isinstance(observation_json, str) or hashlib.sha256(observation_json.encode()).hexdigest() != snapshot["inputSha"]:
        raise ValueError("observation digest mismatch")
    data = json.loads(observation_json)
    sample, selections, quotes = (data[k] for k in ("sample", "selections", "quotes"))
    deadlines = admitted_list(sample, quotes)
    opening = snapshot["previousSlot"] is None
    if opening and not deadlines:
        raise ValueError("original executable issuer venue quote unavailable")
    # The selector cannot sneak another product in through researchCandidates.
    # For held profiles the original monitor/valuation consumes raw quotes;
    # the same entry restriction applies to every selectable new candidate.
    for selection in selections.values():
        if not isinstance(selection, dict) or not isinstance(selection.get("choices"), list):
            raise ValueError("invalid selection")
        for key in ("choices", "researchCandidates"):
            rows = selection.get(key, [])
            if not isinstance(rows, list) or len(rows) > 12 or any(
                    not isinstance(c, dict) or c.get("isin") not in deadlines or
                    c.get("indicative") or c.get("estimated") for c in rows):
                raise ValueError("unadmitted entry choice")
    token = frozen_fx.set(sample.get("issuerFx"))
    try:
        # Apply the same excluded-route gate even to a directly submitted
        # private model request. Valid research-only valuation pairs survive.
        if not 1 <= len(quotes) <= 20 or any(
                not isinstance(i, str) or not valid_isin(i) or not isinstance(q, dict) or
                q.get("isin") != i or excluded_route(q) or
                excluded_route(original.simulation.paper_quote(q, sample["now"], i))
                for i, q in quotes.items()):
            raise ValueError("excluded or invalid product source")
        result = plan_slot(snapshot, observation_json)
    finally:
        frozen_fx.reset(token)
    used = [result["quoteExpiresAt"]] if result["quoteExpiresAt"] is not None else []
    if opening:
        # At least one original opening candidate must remain valid through
        # commit, even if the current market direction truthfully yields WAIT.
        used.append(max(deadlines.values()))
    for p, row in result["accounts"].items():
        if snapshot["accounts"][p]["case"] is None and row["case"] is not None:
            isin = row["case"]["payload"]["product"]["isin"]
            if isin not in deadlines:
                raise ValueError("new case without original venue evidence")
            used.append(deadlines[isin])
    result["quoteExpiresAt"] = min(used) if used else None
    return result


def selection_inputs(data):
    """Original profile routing and separate valuation/entry quote evidence."""
    now, market, monitoring, quotes = (data[k] for k in
        ("now", "classicMarket", "monitoring", "quotes"))
    profiles = original.ACTIVE_PROFILES
    if (type(now) is not int or not isinstance(market, dict) or
            not isinstance(monitoring, dict) or set(monitoring)-set(profiles) or
            not isinstance(quotes, dict) or not 1 <= len(quotes) <= 20):
        raise ValueError("invalid selection input")
    token = frozen_fx.set(data.get("issuerFx"))
    try:
        markets = {p: monitoring[p] if p in monitoring else original.account_market(p, market, now)
                   for p in profiles}
        projected, observed, entries = {}, [], []
        for isin, q in quotes.items():
            if not isinstance(q, dict) or q.get("isin") != isin:
                raise ValueError("wrong quote identity")
            value = original.simulation.paper_quote(q, now, isin)
            if excluded_route(q) or excluded_route(value):
                raise ValueError("excluded product source")
            if observed_pair(q, value, now, isin):
                observed.append(isin)
            # Never inspect a converted or paper-only projection to admit entry.
            if entry_deadline(q, now, isin) is not None:
                entries.append(isin)
            projected[isin] = value
        return {"markets": markets, "quotes": projected,
                "observedQuoteIsins": observed, "entryQuoteIsins": entries}
    finally:
        frozen_fx.reset(token)
