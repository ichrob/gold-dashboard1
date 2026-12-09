"""Offline gold research: causal, bounded spot-proxy comparisons, never orders.

Input: original closed XAU/USD 1m OHLC, epoch milliseconds. No broker access.
The results are hypothetical normalized spot returns, not executable KO returns.
"""
import math
import random
import statistics
from collections import Counter
from contextlib import contextmanager
from contextvars import ContextVar
from datetime import datetime, timezone

VERSION = "gold-intraday-research-v1"
MINUTE = 60000
MAX_BARS = 30000
WARMUP = 200
STRATEGIES = ("trend", "breakout", "fibonacci", "momentum", "reversal",
              "range", "adaptive", "random", "no_trade")
HOLDS = (5, 10, 15, 30, 60, 120, 180, 300)
EXITS = ("fixed_time", "fixed_target", "fib_target", "atr_target",
         "trailing", "momentum", "reversal", "partial", "combined")


# Only the synchronous handset report opts in. Its validated input is owned by
# that run, remains read-only throughout, and cannot be reused across reports.
_report_data = ContextVar("gold_handset_report_data", default=None)


@contextmanager
def share_handset_inputs(raw):
    token = _report_data.set([raw, None, None])
    try:
        yield
    finally:
        _report_data.reset(token)


def normalize(raw):
    shared = _report_data.get()
    if shared is not None and raw is shared[0]:
        if shared[1] is None:
            shared[1] = _normalize(raw)
        return shared[1]
    return _normalize(raw)


def _normalize(raw):
    if not isinstance(raw, list) or len(raw) > MAX_BARS:
        raise ValueError("bounded list required")
    rows = []
    sources = set()
    for b in raw:
        if not isinstance(b, dict) or b.get("instrument") != "XAU/USD":
            raise ValueError("wrong instrument")
        if (b.get("isOpen") is not False or b.get("estimated") is True
                or b.get("providerIsOpen") is True or not b.get("source")):
            raise ValueError("original closed source required")
        t = b.get("openTime")
        p = [b.get(k) for k in ("open", "high", "low", "close")]
        if (type(t) is not int or t < 0 or t % MINUTE or
                not all(type(x) in (int, float) and math.isfinite(x) and x > 0 for x in p)):
            raise ValueError("bad candle")
        o, h, l, c = p
        if not l <= min(o, c) <= max(o, c) <= h:
            raise ValueError("invalid OHLC")
        if rows and t <= rows[-1]["openTime"]:
            raise ValueError("non-increasing or duplicate timestamp")
        rows.append(dict(openTime=t, open=o, high=h, low=l, close=c))
        sources.add(b["source"])
    if len(sources) > 1:
        raise ValueError("mixed source")
    return rows


def features(rows):
    shared = _report_data.get()
    if shared is not None and shared[1] is not None and rows is shared[1]:
        if shared[2] is None:
            shared[2] = _features(rows)
        return shared[2]
    return _features(rows)


def _features(rows):
    result = []
    e = [None] * 3
    contiguous = 0
    for i, b in enumerate(rows):
        c = b["close"]
        if i == 0 or b["openTime"] - rows[i-1]["openTime"] != MINUTE:
            contiguous = 0
            e = [None] * 3
        contiguous += 1
        for j, n in enumerate((20, 50, 200)):
            e[j] = c if e[j] is None else e[j] + 2/(n+1)*(c-e[j])
        if contiguous <= WARMUP:
            result.append(None)
            continue
        window = rows[i-20:i]
        atr = sum(max(rows[j]["high"]-rows[j]["low"],
                      abs(rows[j]["high"]-rows[j-1]["close"]),
                      abs(rows[j]["low"]-rows[j-1]["close"]))
                  for j in range(i-13,i+1))/14
        if atr <= 0:
            result.append(None)
            continue
        hi, lo = max(x["high"] for x in window), min(x["low"] for x in window)
        cs = [x["close"] for x in rows[i-19:i+1]]
        avg, sd = statistics.mean(cs), statistics.pstdev(cs)
        trend = 1 if e[0]>e[1]>e[2] else -1 if e[0]<e[1]<e[2] else 0
        mom = (c-rows[i-5]["close"])/atr
        phase = ("breakout" if c > hi or c < lo else
                 "trend" if abs(e[0]-e[1]) >= atr else "range")
        result.append(dict(atr=atr, hi=hi, lo=lo, avg=avg, sd=sd,
                           trend=trend, mom=mom, phase=phase,
                           gap=(c-e[0])/atr, ema=tuple(e)))
    return result


def signal(name, i, rows, f, confirm=1, max_gap=3.0, fib_level=.5):
    x = f[i]
    if not x or name == "no_trade":
        return 0
    c, t, m = rows[i]["close"], x["trend"], x["mom"]
    if name == "random":
        # Deterministic control, not optimized on outcomes.
        return random.Random(rows[i]["openTime"]).choice((-1, 0, 1))
    if name == "adaptive":
        name = {"breakout":"breakout", "trend":"trend", "range":"range"}[x["phase"]]
    if name == "trend":
        d = t if t*m > .25 else 0
    elif name == "breakout":
        d = 1 if c>x["hi"] else -1 if c<x["lo"] else 0
    elif name == "momentum":
        d = 1 if m>1.5 else -1 if m< -1.5 else 0
    elif name == "fibonacci":
        span = x["hi"]-x["lo"]
        level = x["hi"]-fib_level*span if t==1 else x["lo"]+fib_level*span
        d = t if abs(c-level)<=.5*x["atr"] and t*m>0 else 0
    elif name == "reversal":
        prev = f[i-1]
        d = (1 if prev and prev["mom"]<0<m and prev["gap"]< -1 else
             -1 if prev and prev["mom"]>0>m and prev["gap"]>1 else 0)
    elif name == "range":
        d = (1 if x["phase"]=="range" and c<x["avg"]-1.5*x["sd"] else
             -1 if x["phase"]=="range" and c>x["avg"]+1.5*x["sd"] else 0)
    else:
        raise ValueError("unknown strategy")
    if abs(x["gap"])>max_gap or (confirm>=2 and d*t<=0):
        return 0
    return d


def outcome(rows, f, i, d, hold, exit_mode, delay=0, cost_bps=8):
    start, end = i+1+delay, i+delay+hold
    if end >= len(rows):
        return None
    # No invented prices across feed/session gaps.
    if rows[end]["openTime"]-rows[i]["openTime"] != (end-i)*MINUTE:
        return None
    p = rows[start]["open"]
    a = f[i]["atr"]
    stop, target = p-d*a, p+d*2*a
    if exit_mode=="fib_target":
        target = p+d*max(a, 1.618*(f[i]["hi"]-f[i]["lo"]))
    elif exit_mode=="fixed_target":
        target = p*(1+d*.002)
    best, worst, realized, remaining = 0., 0., 0., 1.
    partial_taken = False
    exit_price = rows[end]["close"]
    actual_end = end
    reason = "time"
    for j in range(start,end+1):
        b = rows[j]
        adverse = b["low"] if d==1 else b["high"]
        favorable = b["high"] if d==1 else b["low"]
        worst = min(worst,d*(adverse-p)/p)
        # Ambiguous intrabar ordering: stop first, adverse open gap respected.
        if d*(adverse-stop)<=0:
            exit_price = min(stop,b["open"]) if d==1 else max(stop,b["open"])
            actual_end, reason = j, "stop"
            break
        if exit_mode in ("fixed_target","fib_target","atr_target","combined") and d*(favorable-target)>=0:
            exit_price, actual_end, reason = target, j, "target"
            best = max(best,d*(target-p)/p)
            break
        best = max(best,d*(favorable-p)/p)
        if exit_mode=="partial" and not partial_taken and d*(favorable-p)>=a:
            realized = .5*a/p
            remaining = .5
            partial_taken = True
        # Updates use the closed bar and affect only subsequent bars.
        if exit_mode in ("trailing","combined"):
            candidate = p+d*(best*p-a)
            stop = max(stop,candidate) if d==1 else min(stop,candidate)
        x = f[j]
        if j<end and x and ((exit_mode in ("momentum","combined") and d*x["mom"]<0)
                            or (exit_mode=="reversal" and d*x["trend"]<0)):
            exit_price, actual_end, reason = rows[j+1]["open"], j+1, "signal"
            break
    gross = realized + remaining*d*(exit_price-p)/p
    return dict(net=gross-2*cost_bps/10000, gross=gross, mfe=best, mae=worst,
                end=actual_end, reason=reason, direction=d, phase=f[i]["phase"],
                signalAt=rows[i]["openTime"])


def summarize(trades):
    values = [t["net"] for t in trades]
    wins = sum(x for x in values if x>0)
    losses = -sum(x for x in values if x<0)
    equity = peak = 1.
    dd = 0.
    for v in values:
        equity *= 1+v
        peak = max(peak,equity)
        dd = max(dd,1-equity/peak)
    return dict(trades=len(values), netPct=100*(equity-1),
                expectancyPct=100*statistics.mean(values) if values else None,
                hitRate=sum(x>0 for x in values)/len(values) if values else None,
                profitFactor=wins/losses if losses else None,
                maxDrawdownPct=100*dd, exitReasons=dict(Counter(t["reason"] for t in trades)),
                long=sum(t["direction"]==1 for t in trades), short=sum(t["direction"]==-1 for t in trades),
                meanMfePct=100*statistics.mean(t["mfe"] for t in trades) if trades else None,
                meanMaePct=100*statistics.mean(t["mae"] for t in trades) if trades else None)


def evaluate(rows, f, start, end, name, hold=60, mode="fixed_time",
             cost=8, confirm=1, gap=3., delay=0, fib=.5, *, return_trades=False):
    trades, rejected = [], Counter()
    i = max(start,WARMUP)
    while i+hold+delay<end:
        d = signal(name,i,rows,f,confirm,gap,fib)
        if not d:
            rejected["no_signal_or_filter"] += 1
            i += 1
            continue
        t = outcome(rows,f,i,d,hold,mode,delay,cost)
        if t is None:
            rejected["missing_contiguous_evidence"] += 1
            i += 1
            continue
        trades.append(t)
        i = t["end"]+1
    result = summarize(trades)
    result["rejected"] = dict(rejected)
    result["phases"] = {p:summarize([t for t in trades if t["phase"]==p])
                        for p in ("trend","range","breakout")}
    result["hoursUTC"] = {str(h):summarize([t for t in trades if
        datetime.fromtimestamp(t["signalAt"]/1000,timezone.utc).hour==h])
        for h in sorted({datetime.fromtimestamp(t["signalAt"]/1000,timezone.utc).hour for t in trades})}
    if return_trades:
        result["tradeEvidence"] = trades
    return result


def research(raw):
    rows = normalize(raw)
    if len(rows)<2400:
        return dict(version=VERSION,status="insufficient_data",bars=len(rows),productNetValidated=False)
    f = features(rows)
    split = len(rows)*2//3
    # Predeclared one-factor variants; never select using the holdout.
    variants = [(n, n, 60,"fixed_time",8,1,3.,0,.5) for n in STRATEGIES]
    variants += [(f"hold-{h}","trend",h,"fixed_time",8,1,3.,0,.5) for h in HOLDS]
    variants += [(f"exit-{m}","trend",60,m,8,1,3.,0,.5) for m in EXITS]
    variants += [(f"cost-{c}","trend",60,"fixed_time",c,1,3.,0,.5) for c in (0,24,48)]
    variants += [(f"ema-gap-{g}","trend",60,"fixed_time",8,1,g,0,.5) for g in (1.,1.5,2.5,10.)]
    variants += [(f"confirm-{c}","momentum",60,"fixed_time",8,c,3.,0,.5) for c in (1,2)]
    variants += [(f"delay-{d}","trend",60,"fixed_time",8,1,3.,d,.5) for d in (1,5,10)]
    variants += [(f"fib-{v}","fibonacci",60,"fixed_time",8,1,3.,0,v) for v in (.382,.618)]
    reports = {}
    for key,*args in variants:
        reports[key] = dict(discovery=evaluate(rows,f,WARMUP,split,*args),
                            holdout=evaluate(rows,f,split,len(rows),*args))
    return dict(version=VERSION,status="descriptive_only",bars=len(rows),
                holdoutStartsAt=rows[split]["openTime"], assumptions="Unleveraged spot proxy; assumed costs, no executable product prices",
                productNetValidated=False,automaticOrder=False,liveRuleChanged=False,
                studies=reports,unavailable=["news_event_source", "cross_asset_asof_data",
                "historical_product_quotes_KO_FX", "forward_persistence", "walk_forward",
                "monte_carlo", "paired_rejected_signal_outcomes", "multi_timeframe",
                "matched_random_control", "intrabar_path", "leverage_and_risk_sizing",
                "mobile_dashboard"])
