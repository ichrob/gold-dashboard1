"""Additional predeclared, causal research hypotheses; not live Bob rules."""
import os
import statistics

import gold_intraday_research as lab

EXTRA = ("trend_pullback", "volatility_breakout")


def signal(name, i, rows, features):
    if name not in EXTRA:
        raise ValueError("unknown extra hypothesis")
    if i < 21 or not features[i] or not features[i-1]:
        return 0
    x, p = features[i], features[i-1]
    c = rows[i]["close"]
    if name == "trend_pullback":
        d = x["trend"]
        # Previous completed bar retraced near/beyond EMA20; the current
        # completed bar crosses back in trend direction. No future candles.
        if d and p["trend"] == d and -.75 <= d*p["gap"] <= 0 and 0 < d*x["gap"] <= 1.5 and d*x["mom"] > 0:
            return d
        return 0
    prior = features[i-20:i]
    if any(v is None for v in prior):
        return 0
    typical = statistics.median(v["atr"] for v in prior)
    if typical <= 0 or x["atr"] < 1.25*typical:
        return 0
    # Range breakout plus expansion of observed ATR versus prior bars.
    return 1 if c > x["hi"] else -1 if c < x["lo"] else 0


def evaluate(rows, features, start, end, name, *, hold=60, cost=8):
    if any(k in os.environ for k in ("RENDER","RENDER_SERVICE_ID","RENDER_EXTERNAL_URL")):
        raise ValueError("external executor required")
    if name not in EXTRA or hold not in (30,60,120,180,300) or cost not in (8,24):
        raise ValueError("unknown frozen hypothesis or parameters")
    i = max(start,lab.WARMUP)
    trades = []
    while i+hold < end:
        d = signal(name,i,rows,features)
        if d:
            t = lab.outcome(rows,features,i,d,hold,"fixed_time",0,cost)
            if t is not None:
                trades.append(t)
                i=t["end"]+1
                continue
        i+=1
    return dict(tradeEvidence=trades)
