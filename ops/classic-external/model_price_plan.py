"""Explicit intrinsic-price PAPER experiment; never quotes or execution authority.

Private stateless model for the eight original signal profiles. The modeled
execution costs and deterministic product ranking are assumptions, separate from
the original exchange-quote campaign and every broker/approval path.
"""
import copy
import math
from datetime import datetime
import bob_classic_isolated_paper_classic_writer as original

CAMPAIGN = "classic-model-price-20261210"
CAPITAL = dict.fromkeys(original.ACTIVE_PROFILES, 1000) | original.CAPITAL
VERSION = "intrinsic-paper-v1"
HALF_SPREAD = .005  # assumed, not issuer spread
SLIPPAGE = .0005
FEE = 1.
MAX_AGE = 60000
MAX_GAP = 90000


def positive(x):
    return type(x) in (int, float) and math.isfinite(x) and x > 0


def local(t):
    return datetime.fromtimestamp(t / 1000, original.ZONE)


def today(t):
    return local(t).date().isoformat()


def mark(product, gold, rate):
    sign = 1 if product["direction"] == "LONG" else -1
    return sign * (gold - product["strike"]) * product["ratio"] * rate


def valid_terms(t, now):
    return (isinstance(t, dict) and t.get("contractClockVersion") == 2
            and t.get("currency") == "EUR" and t.get("underlying") == "XAU/USD"
            and original.simulation.finite(t.get("checked"))
            and 0 <= now - t["checked"] and today(t["checked"]) == today(now)
            and t.get("direction") in ("LONG", "SHORT")
            and all(positive(t.get(k)) for k in ("strike", "ko", "ratio"))
            and t.get("termsBasis") in ("dated-issuer", "fixed-classic-before-maturity")
            and (t["termsBasis"] != "dated-issuer" or t.get("termsDate") == today(now))
            and "validBefore" in t and (t["validBefore"] is None or
                type(t["validBefore"]) is int and t["validBefore"] > now)
            and (t["ko"] >= t["strike"] if t["direction"] == "LONG" else t["ko"] <= t["strike"]))


def initialize(start, ends):
    if set(ends) != set(CAPITAL) or any(type(v) is not int or v <= start for v in ends.values()):
        raise ValueError("campaign deadlines")
    return {"campaign": CAMPAIGN, "version": VERSION, "startAt": start, "lastMinute": None,
            "modelOnly": True, "realOrders": False, "costAssumptions":{"halfSpread":HALF_SPREAD,"slippagePerSide":SLIPPAGE,"feePerOrderEur":FEE},"accounts": {
                p: {"profile": p, "initialCapital": c, "cash": c, "equity": c, "realized": 0.,
                    "fees": 0., "entries": 0, "exits": 0, "unknown": 0, "position": None,
                    "endAt": ends[p], "day": today(start), "openingEquity": c, "lastEntryKey": None,
                    "lastStopBar": None, "excluded": [], "status": "waiting", "checkedAt": None}
                for p, c in CAPITAL.items()}}


def exit_units(a, pos, units, model_exit, reason, now):
    if not positive(model_exit) or type(units) is not int or not 0 < units <= pos["units"]:
        raise ValueError("invalid modeled settlement")
    proceeds = units * model_exit
    cost = FEE + proceeds * SLIPPAGE
    a["cash"] += proceeds - cost
    a["fees"] += cost
    a["realized"] += proceeds - cost - units * pos["entryModelPrice"]
    pos["units"] -= units
    event = {"kind": reason, "at": now, "caseId": pos["id"], "isin": pos["isin"], "units": units, "modelExitPrice": model_exit,
             "costModelEur": cost, "executable": False, "modelOnly": True}
    pos["events"].append(event)
    if not pos["units"]:
        a["exits"] += 1
        a["position"] = None
    return event


def unknown(a, pos, reason, now):
    # A gap, crossed KO, expired or missing contract must never manufacture
    # either a winning exit or a zero-recovery quote. Keep the cash and
    # unsettled units; block new entries until separately reviewed.
    if not pos.get("unresolved"):
        a["unknown"] += 1
        pos["unresolved"] = reason
        pos["events"].append({"kind": "unresolved", "at": now, "caseId":pos["id"], "isin":pos["isin"], "reason": reason,
                              "modelOnly": True, "executable": False})
    a["status"] = "unresolved"
    a["equity"] = None


def process_account(a, market, held_market, terms, rate, now):
    policy = original.profiles.POLICIES[a["profile"]]
    gold = market["price"]
    at = market["dataAt"]
    a["checkedAt"] = now
    a["lastGoldAt"] = at
    if a["day"] != today(now):
        a.update(day=today(now), openingEquity=a["equity"], excluded=[])
    pos = a["position"]
    events = []
    if pos:
        a["status"] = "holding"
        if pos.get("unresolved"):
            a["status"] = "unresolved"
            return events
        if at <= pos["lastAt"]:
            a["status"] = "waiting-new-spot"
            return events
        if at - pos["lastAt"] > MAX_GAP:
            unknown(a, pos, "observed-spot-gap", now)
            return events
        t = terms.get(pos["isin"])
        if not valid_terms(t, now) or any(t[k] != pos["terms"][k] for k in ("direction","strike","ko","ratio")):
            unknown(a, pos, "contract-stale-or-changed", now)
            return events
        sign = 1 if pos["terms"]["direction"] == "LONG" else -1
        distance = sign * (gold - t["ko"]) / gold
        if distance <= 0:
            a["excluded"].append(pos["isin"])
            unknown(a, pos, "observed-gold-barrier-crossing-not-issuer-event", now)
            return events
        value = mark(t, gold, rate)
        if not positive(value):
            unknown(a, pos, "nonpositive-intrinsic", now)
            return events
        price = value * (1 - HALF_SPREAD)
        pos["lastAt"] = at
        m = held_market
        if not isinstance(m, dict) or m.get("dataAt") != at or m.get("price") != gold:
            unknown(a, pos, "missing-monitor", now)
            return events
        trade = pos["engine"]["trade"]
        atr = m.get("atr")
        buffer = max(.015, 1.5 * atr / gold if positive(atr) else .015)
        stopped = sign * (gold - trade["stop"]) <= 0
        target_hit = sign * (gold - trade["target"]) >= 0
        trend = m.get("trendContext") or {}
        intact = m.get("ready") and trend.get("available") is True and trend.get("intact") is True and trend.get("direction") == trade["dir"]
        reason = None
        if distance <= buffer:
            reason = "ko-safety-exit"
            a["excluded"].append(pos["isin"])
        elif stopped:
            reason = "stop"
            a["lastStopBar"] = m.get("analysisBarAt")
        elif now >= pos["endsAt"]:
            reason = "time-exit"
        elif not intact and m.get("ready") and m.get("direction") in ("LONG","SHORT") and m["direction"] != trade["dir"]:
            reason = "reversal-exit"
        if reason:
            events.append(exit_units(a, pos, pos["units"], price, reason, now))
        else:
            if target_hit and not pos["partialTaken"]:
                u = max(1, pos["units"] // 2)
                events.append(exit_units(a, pos, u, price, "partial-profit", now))
                pos["partialTaken"] = True
            if a["position"] is not None:
                old_stop, old_target = trade["stop"], trade["target"]
                settings = {"timeframe": "15m", "trailAtr": 1.5,
                    "trade": {**trade, "stop": pos["plan"]["stop"], "target": pos["plan"]["target"]}}
                engine, alerts = original.simulation.background_push.advance(pos["engine"], settings, m,
                                      False, True, now=now, log=False)
                next_trade = engine["trade"]
                # An independent numerical invariant prevents a loosened stop,
                # even if a future original evaluator produces an invalid plan.
                next_trade["stop"] = (max if sign == 1 else min)(old_stop, next_trade["stop"])
                pos["engine"] = engine
                if target_hit and not intact and next_trade["target"] == old_target:
                    events.append(exit_units(a, pos, pos["units"], price, "target-exit", now))
                elif m.get("ready") and any(e.get("data",{}).get("eventKind") == "profit-weak" for e in alerts):
                    events.append(exit_units(a, pos, pos["units"], price, "profit-taking", now))
        a["equity"] = a["cash"] + (a["position"]["units"] * price if a["position"] else 0)
        if a["position"] is None:
            a["status"] = "closed-model-position"
        return events

    a["equity"] = a["cash"]
    a["status"] = "waiting"
    if now >= a["endAt"]:
        a["status"] = "completed"
        return events
    m = original.account_market(a["profile"], market, now)
    plan = m.get("plan")
    if (m.get("ready") is not True or m.get("priceFresh") is not True
        or not (m.get("session") or {}).get("entryAllowed")
        or not original.simulation.paper_entry_window(now)
        or not original.simulation.stop_target_audit.valid_plan(plan)
        or plan.get("kind") != "candidate" or plan.get("entrySuitable") is False
        or plan.get("direction") != m.get("direction")
        or abs(plan["entry"]-gold) > .01
        or original.profiles.entry_block_reason(policy, m)):
        a["reason"] = "original-profile-signal-wait"
        return events
    if (not positive(a["openingEquity"]) or a["equity"] - a["openingEquity"] <=
          -policy["daily_loss_fraction"] * a["openingEquity"]):
        a["reason"] = "day-loss-gate"
        return events
    bar = m.get("analysisBarAt")
    key = [m.get("ruleVersion"), bar, m.get("direction")]
    if (type(bar) is not int or (a["lastStopBar"] is not None and bar <= a["lastStopBar"]) or
        key == a["lastEntryKey"]):
        a["reason"] = "duplicate-or-reentry-gate"
        return events
    sign = 1 if m["direction"] == "LONG" else -1
    atr = m.get("atr")
    buffer = max(.015, 1.5 * atr/gold if positive(atr) else .015)
    budget = min(a["cash"], a["equity"] * policy["exposure_fraction"])
    candidates = []
    for isin, t in terms.items():
        if not valid_terms(t, now) or t["direction"] != m["direction"] or isin in a["excluded"]:
            continue
        dist = sign * (gold-t["ko"]) / gold
        if dist <= buffer+.005 or sign*(plan["stop"]-t["ko"]) <= gold*buffer:
            continue
        value = mark(t,gold,rate)
        if not positive(value) or (t["validBefore"] is not None and t["validBefore"]<=now+120000):
            continue
        price = value*(1+HALF_SPREAD)
        if not 1 <= gold*t["ratio"]*rate/price <= 10:
            continue
        units = max(0, math.floor((budget-3*FEE)/(price*(1+SLIPPAGE))))
        # Additional conservative bound: estimated stop loss plus round-trip
        # charges may not exceed the remaining original daily loss allowance.
        stop_value = mark(t, plan["stop"], rate)
        risk_unit = price - max(0.,stop_value)*(1-HALF_SPREAD)*(1-SLIPPAGE) + price*SLIPPAGE
        risk_budget = max(0., policy["daily_loss_fraction"]*a["openingEquity"] + a["equity"]-a["openingEquity"])
        if positive(risk_unit):
            units = min(units, max(0, math.floor((risk_budget-3*FEE)/risk_unit)))
        if units:
            candidates.append((-dist, isin, price, units, t))
    if not candidates:
        a["reason"] = "no-eligible-modeled-product"
        return events
    _,isin,price,units,t = sorted(candidates,key=lambda x:(x[0],x[1]))[0]
    allocated = price*units
    cost = FEE+allocated*SLIPPAGE
    if allocated + cost > a["cash"]:
        raise ValueError("negative model cash")
    a["cash"] -= allocated+cost
    a["realized"] -= cost
    a["fees"] += cost
    end = min(now+int(policy.get("max_holding_minutes",240))*60000,
              int(local(now).replace(hour=21,minute=45,second=0,microsecond=0).timestamp()*1000),
              a["endAt"])
    if t["validBefore"] is not None:
        end = min(end, t["validBefore"]-60000)
    if end <= now:
        raise ValueError("insufficient contract holding window")
    import hashlib, json
    ident = hashlib.sha256(json.dumps([CAMPAIGN,a["profile"],key,isin],sort_keys=True).encode()).hexdigest()
    trade = {"tradeId": ident, "dir": m["direction"], "entry": plan["entry"], "stop": plan["stop"],
             "target": plan["target"], "initialRisk": abs(plan["entry"]-plan["stop"]),
             "instrument": "XAU/USD", "active": True, "product": None}
    event = {"kind":"model-entry","at":now,"caseId":ident,"isin":isin,"terms":copy.deepcopy(t),"units":units,"modelEntryPrice":price,
             "costModelEur":cost,"executable":False,"modelOnly":True}
    pos = {"id": ident, "isin": isin, "terms":copy.deepcopy(t), "units":units, "initialUnits":units,
           "entryModelPrice":price, "lastAt":at,"endsAt":end,"plan":copy.deepcopy(plan),
           "engine":{"trade":trade},"partialTaken":False,"events":[event]}
    a.update(position=pos, entries=a["entries"]+1, lastEntryKey=key, status="model-position",
             equity=a["cash"]+units*mark(t,gold,rate)*(1-HALF_SPREAD))
    events.append(event)
    return events


def plan_model(packet):
    if set(packet) != {"state","ends","scheduledTime","sample","terms","fx"}:
        raise ValueError("model packet shape")
    sample, now, minute = packet["sample"],packet["sample"]["now"],packet["scheduledTime"]
    market = sample["classicMarket"]
    fx = packet["fx"]
    spot = sample["spots"]
    at = original.simulation.stamp(spot["spot_price_as_of"])
    if (type(now) is not int or type(minute) is not int or minute%60000 or not minute <= now < minute+60000
        or not original.trading_date(local(now).date()) or original.simulation.background_push.degiro_session(now)!="trading"
        or spot.get("is_genuine_xauusd_spot") is not True or spot.get("estimated") is not False
        or at is None or not 0 <= now-at <= MAX_AGE
        or market.get("priceFresh") is not True or market.get("price") != spot.get("xaus") or market.get("dataAt") != at
        or sample.get("classicInputStatus") != "policy-confirmed"
        or type(market.get("analysisBarAt")) is not int or not 0<=now-market["analysisBarAt"]<=1200000
        or not sample.get("classicPolicy",{}).get("issuedAt",now+1)<=now<sample.get("classicPolicy",{}).get("expiresAt",0)
        or market.get("learningPolicy") != "entry-filter-v2-guarded:baseline"
        or sample.get("classicPolicy",{}).get("sourceDigest") != "2337776158b70c355fe7093c750988eb34f7f8d0c0a80a92b980254993fc341b"
        or fx.get("source") != "BiQuote EUR/USD" or not positive(fx.get("rate"))
        or type(fx.get("at")) is not int or not 0 <= now-fx["at"] <= MAX_AGE or abs(fx["at"]-at)>15000):
        raise ValueError("unconfirmed model inputs")
    terms = packet["terms"]
    if not isinstance(terms,dict) or not 1 <= len(terms)<=12:
        raise ValueError("terms count")
    usable = {k:v for k,v in terms.items() if valid_terms(v,now)}
    if not usable:
        raise ValueError("no verified current model terms")
    state = copy.deepcopy(packet["state"]) if packet["state"] is not None else initialize(now,packet["ends"])
    if (state.get("campaign") != CAMPAIGN or state.get("version")!=VERSION or state.get("modelOnly") is not True
        or state.get("realOrders") is not False or set(state["accounts"]) != set(CAPITAL)
        or (state["lastMinute"] is not None and state["lastMinute"]>=minute)):
        raise ValueError("state identity")
    events = {}
    for p in original.ACTIVE_PROFILES:
        a=state["accounts"][p]
        if a["profile"]!=p or a["initialCapital"]!=CAPITAL[p] or a["endAt"]!=packet["ends"][p]:
            raise ValueError("account identity")
        events[p] = process_account(a,market,sample["monitoring"].get(p),usable,fx["rate"],now)
    state["lastMinute"]=minute
    return {"campaign": CAMPAIGN, "version": VERSION, "modelOnly":True,"realOrders":False,
            "state":state,"events":events,"checked":len(state["accounts"]),"priceCount":sum(
            (1 if mark(t,market["price"],fx["rate"])>0 and
             (1 if t["direction"]=="LONG" else -1)*(market["price"]-t["ko"])>0 else 0)
            for t in usable.values()),"goldAt":at,"fxAt":fx["at"]}
