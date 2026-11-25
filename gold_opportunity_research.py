"""Research-only counterfactual audit of predeclared opportunity filters.

Same candidate, entry, horizon, stop and cost for every arm; no real trades.
Windows are reserved before outcomes, including rejected candidates.
Counts are hypothetical and apply only to this offline spot model.
"""
import math
import random
import statistics
from collections import Counter

import gold_intraday_research as lab

VERSION = "gold-opportunity-audit-v1"
HOLD = 60
COSTS = (8, 24)
CANDIDATES = ("momentum", "breakout", "trend", "fibonacci", "reversal", "range")
POLICIES = ("both_filters", "ema_only", "confirmation_only", "neither")
EMA_LIMIT = 2.5


def _stats(values):
    return dict(cases=len(values), positive=sum(v>0 for v in values),
                negative=sum(v<0 for v in values), flat=sum(v==0 for v in values),
                additiveNetPct=100*sum(values),
                meanNetPct=100*statistics.mean(values) if values else None)


def audit(raw, *, strategy="momentum", hold=HOLD):
    if strategy not in CANDIDATES or type(hold) is not int or hold not in lab.HOLDS:
        raise ValueError("predeclared strategy/horizon required")
    rows = lab.normalize(raw)
    f = lab.features(rows)
    arms = {str(c):{p:dict(accepted=[], rejected=[], unknownAccepted=0,
                           unknownRejected=0) for p in POLICIES} for c in COSTS}
    reasons = Counter()
    cohorts = Counter()
    unknown = candidates = 0
    random_net = {str(c):[] for c in COSTS}
    random_unknown = 0
    # Use only final chronological third; no parameter selection.
    i = max(lab.WARMUP, len(rows)*2//3)
    while i+hold<len(rows):
        x = f[i]
        d = lab.signal(strategy,i,rows,f,confirm=1,max_gap=math.inf)
        if not x or not d:
            i += 1
            continue
        candidates += 1
        ema = abs(x["gap"])<=EMA_LIMIT
        confirmation = d*x["trend"]>0
        accepted = dict(both_filters=ema and confirmation, ema_only=ema,
                        confirmation_only=confirmation, neither=True)
        reason = ("accepted" if ema and confirmation else
                  "ema_and_confirmation" if not ema and not confirmation else
                  "ema" if not ema else "confirmation")
        reasons[reason]+=1
        cohorts[(reason,x["phase"],str(d))]+=1
        random_side = random.Random(rows[i]["openTime"]+113).choice((-1,1))
        t=lab.outcome(rows,f,i,d,hold,"fixed_time",cost_bps=0)
        rt=lab.outcome(rows,f,i,random_side,hold,"fixed_time",cost_bps=0)
        if t is None:
            unknown+=1
        if rt is None:
            random_unknown+=1
        for cost in COSTS:
            for p,allow in accepted.items():
                g=arms[str(cost)][p]
                if t is None:
                    g["unknownAccepted" if allow else "unknownRejected"]+=1
                else:
                    g["accepted" if allow else "rejected"].append(t["gross"]-2*cost/10000)
            if rt is not None:
                random_net[str(cost)].append(rt["gross"]-2*cost/10000)
        # Fixed reservation independent of actual exits, direction or acceptance.
        i += hold+1
    result={}
    for cost,policies in arms.items():
        result[cost]={}
        for name,g in policies.items():
            a,r=g.pop("accepted"),g.pop("rejected")
            result[cost][name]=dict(**g,accepted=_stats(a),rejected=_stats(r),
                missedProfitable=len([v for v in r if v>0]),
                avoidedLosses=len([v for v in r if v<0]),
                missedProfitPct=100*sum(v for v in r if v>0),
                avoidedLossPct=-100*sum(v for v in r if v<0))
    return dict(version=VERSION,status="descriptive_only" if candidates-unknown>=30
                else "insufficient_evidence",strategy=strategy,holdMinutes=hold,
                candidates=candidates,unknown=unknown,reasons=dict(reasons),
                cohorts=[dict(reason=k[0],phase=k[1],direction=int(k[2]),cases=v)
                         for k,v in sorted(cohorts.items())],
                costs=result,randomDirectionControl={c:_stats(v) for c,v in random_net.items()},
                randomUnknown=random_unknown,
                note="Additive spot-model cases, not account returns; random direction matched on candidate windows only, not realized exposure or direction mix.",
                productNetValidated=False,automaticOrder=False,liveRuleChanged=False)
