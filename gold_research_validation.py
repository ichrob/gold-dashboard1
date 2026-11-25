"""Predeclared offline validation of the intraday spot proxy.

No execution or policy side effects. Rolling selection uses only each preceding
training slice. Bootstrap resamples consecutive observed trading-day blocks;
it is a descriptive sensitivity analysis, not a calibrated loss forecast.
"""
import math
import random
import statistics
from datetime import datetime, timezone

import gold_intraday_research as lab

VERSION = "gold-research-validation-v1"
CANDIDATES = ("trend", "breakout", "fibonacci", "momentum", "reversal", "range")
HOLD = 60
TRAIN = 2400
TEST = 1200
MIN_TRADES = 20
MAX_FOLDS = 6
BASE_COST = 8
STRESS_COST = 24


def day_key(ms):
    return datetime.fromtimestamp(ms/1000, timezone.utc).date().isoformat()


def block_bootstrap(trades, observed_days, *, seed=1729, draws=500, block=3):
    """Keep the within-day order and day clustering; include zero-trade days."""
    days = sorted(set(observed_days))
    groups = {d: [] for d in days}
    for t in trades:
        day = day_key(t["signalAt"])
        if day not in groups:
            raise ValueError("trade outside observation days")
        v = t["net"]
        if not math.isfinite(v) or v <= -1:
            raise ValueError("invalid proxy return")
        groups[day].append(v)
    if len(days) < 20 or len(trades) < 30:
        return dict(status="insufficient_sample", days=len(days), trades=len(trades))
    if not 1 <= draws <= 2000 or not 1 <= block <= len(days):
        raise ValueError("invalid bootstrap bounds")
    rng = random.Random(seed)
    finals, drawdowns = [], []
    for _ in range(draws):
        path = []
        while len(path) < len(days):
            i = rng.randrange(len(days)-block+1)
            path.extend(days[i:i+block])
        equity = peak = 1.
        dd = 0.
        for day in path[:len(days)]:
            for v in groups[day]:
                equity *= 1+v
                peak = max(peak,equity)
                dd = max(dd,1-equity/peak)
        finals.append(100*(equity-1))
        drawdowns.append(100*dd)
    def q(xs,p):
        xs = sorted(xs)
        return xs[int((len(xs)-1)*p)]
    return dict(status="descriptive_only", days=len(days), trades=len(trades),
                draws=draws, blockDays=block, seed=seed,
                netPctP05=q(finals,.05), netPctMedian=q(finals,.5),
                netPctP95=q(finals,.95), closedDrawdownPctP95=q(drawdowns,.95),
                negativePathFraction=sum(x<0 for x in finals)/draws)


def validate(raw):
    rows = lab.normalize(raw)
    f = lab.features(rows)
    # Disjoint forward slices. The extra 60 bars between train and test are
    # never scored in the training window, guarding against boundary leakage.
    starts = list(range(TRAIN+HOLD, len(rows)-TEST+1, TEST))[-MAX_FOLDS:]
    folds, selected_trades, baseline_trades, stress_trades, days = [], [], [], [], set()
    for start in starts:
        train_end = start-HOLD
        train_start = train_end-TRAIN
        scores = {}
        for name in CANDIDATES:
            base = lab.evaluate(rows,f,train_start,train_end,name,HOLD,cost=BASE_COST)
            stress = lab.evaluate(rows,f,train_start,train_end,name,HOLD,cost=STRESS_COST)
            if (base["trades"]>=MIN_TRADES and stress["trades"]>=MIN_TRADES
                    and base["netPct"]>0 and stress["netPct"]>0):
                scores[name] = min(base["netPct"],stress["netPct"])
        # No qualified strategy is a valid result, not a forced entry.
        chosen = max(sorted(scores),key=scores.get) if scores else "no_trade"
        end = start+TEST
        a = lab.evaluate(rows,f,start,end,chosen,HOLD,cost=BASE_COST,return_trades=True)
        s = lab.evaluate(rows,f,start,end,chosen,HOLD,cost=STRESS_COST,return_trades=True)
        b = lab.evaluate(rows,f,start,end,"trend",HOLD,cost=BASE_COST,return_trades=True)
        selected_trades.extend(a.pop("tradeEvidence"))
        stress_trades.extend(s.pop("tradeEvidence"))
        baseline_trades.extend(b.pop("tradeEvidence"))
        days.update(day_key(x["openTime"]) for x in rows[start:end])
        folds.append(dict(trainStartAt=rows[train_start]["openTime"],
                          trainEndAt=rows[train_end-1]["openTime"],
                          testStartAt=rows[start]["openTime"],
                          testEndAt=rows[end-1]["openTime"],
                          selected=chosen, eligibleTrainingScores=scores,
                          standard=a, stress=s, baseline=b))
    return dict(version=VERSION, status="descriptive_only" if len(folds)>=3 else "insufficient_sample",
                folds=folds, selected=lab.summarize(selected_trades),
                baseline=lab.summarize(baseline_trades), stress=lab.summarize(stress_trades),
                bootstrap=block_bootstrap(selected_trades,days),
                stressBootstrap=block_bootstrap(stress_trades,days),
                baselineBootstrap=block_bootstrap(baseline_trades,days),
                costKind="assumed spot basis points", productNetValidated=False,
                automaticOrder=False, liveRuleChanged=False,
                note="Historical rolling research; not untouched prospective evidence.")
