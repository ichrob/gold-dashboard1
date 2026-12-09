"""Private synchronous entry for the original classic models, with no external I/O."""
from datetime import datetime
import json
from bob_classic_isolated_paper_classic_cloudflare import plan_slot
from bob_classic_isolated_sg_quotes import frozen_fx
import bob_classic_isolated_paper_classic_writer as original


def plan(snapshot, observation_json):
    # Only evidence in the exact hashed observation is in scope. plan_slot
    # verifies the digest before evaluating any model. No FX fetch or fallback.
    data = json.loads(observation_json)
    token = frozen_fx.set(data['sample'].get('issuerFx'))
    try:
        return plan_slot(snapshot, observation_json)
    finally:
        frozen_fx.reset(token)


def selection_inputs(data):
    """Original profile routing and private paper quote projection, no I/O."""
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
        projected, accepted = {}, []
        for isin, q in quotes.items():
            if not isinstance(q, dict) or q.get("isin") != isin:
                raise ValueError("wrong quote identity")
            value = original.simulation.paper_quote(q, now, isin)
            # The original model independently evaluates the actual bid/ask
            # and terms. Do not turn chart prices or an excluded route into
            # an opening prerequisite. Quote gaps remain raw in the ledger.
            meta = value.get("metadata") or {}
            conditions = value.get("conditions") or {}
            ko = conditions.get("ko") or {}
            source = " ".join(str(x.get(k, "")) for x in (q, value)
                              for k in ("source", "venue")).lower()
            excluded = any(part in source for part in ("onvista", "swiss dots", "otc"))
            if excluded:
                # For the new campaign the owner's excluded provider routes
                # cannot be selection candidates. Raw source evidence is kept
                # in the product input but a plan must not use it.
                raise ValueError("excluded product source")
            if (value.get("productVerified") is True and not value.get("sourceDisabled") and
                    meta.get("status") == 1 and meta.get("underlyingType") == "SPOT" and
                    meta.get("underlying") == "XAU/USD" and not meta.get("tradingHalted") and
                    ko.get("conditionVerified") is True and ko.get("validityUnconfirmed") is not True and
                    isinstance(ko.get("source"), str) and bool(ko["source"]) and
                    ko.get("dateText") == datetime.fromtimestamp(now / 1000, original.ZONE).strftime("%d.%m.%Y") and
                    original.simulation.finite(ko.get("value")) and
                    original.simulation.fresh_quote(q, now, isin) is not None):
                accepted.append(isin)
            projected[isin] = value
        return {"markets": markets, "quotes": projected, "observedQuoteIsins": accepted}
    finally:
        frozen_fx.reset(token)
