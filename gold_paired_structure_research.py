"""Bounded historical reference-candle study; no product or execution evidence."""
import gold_intraday_research as lab

VERSION = "paired-structure-close-v1"
MAX_CASES = 40
HOLD = 60
ARMS = ("structure15m", "structure5m", "structure1m")


def plan(history, entry, side, frame):
    step = frame * lab.MINUTE
    groups = []
    for i in range(0, len(history), frame):
        chunk = history[i:i+frame]
        if len(chunk) != frame or chunk[0]["openTime"] % step:
            continue
        groups.append(dict(high=max(b["high"] for b in chunk),
                           low=min(b["low"] for b in chunk), close=chunk[-1]["close"]))
    recent = groups[-max(40 if frame == 15 else 12, 15):]
    if len(recent) < (40 if frame == 15 else 15):
        return None
    last = recent[-15:]
    atr = sum(max(b["high"]-b["low"], abs(b["high"]-a["close"]),
                  abs(b["low"]-a["close"])) for a,b in zip(last,last[1:]))/14
    if atr <= 0:
        return None
    structure = recent[-(40 if frame == 15 else 12):]
    level = (min(b["low"] for b in structure)-.2*atr if side == 1
             else max(b["high"] for b in structure)+.2*atr)
    stop = min(level,entry-1.5*atr) if side == 1 else max(level,entry+1.5*atr)
    target = entry+side*2*abs(entry-stop)
    if min(stop,target)<=0:
        return None
    return stop,target


def outcome(rows, entry, side, levels):
    stop,target = levels
    mfe=mae=0.
    for n,b in enumerate(rows,1):
        p=b["close"]
        move=side*(p-entry)/entry*100
        mfe=max(mfe,move)
        mae=max(mae,-move)
        reason=("stop" if side*(p-stop)<=0 else
                "target" if side*(p-target)>=0 else "horizon" if n==len(rows) else None)
        if reason:
            return dict(move=move,mfe=mfe,mae=mae,giveback=mfe-move,
                        minutes=n,reason=reason)
    raise ValueError("empty followup")


def study(rows, features):
    # Existing momentum signal in held-out final third; fixed chronological,
    # nonoverlapping 60-minute windows. Entry and exits at observed closes.
    # 15m comparator is a structure approximation, NOT Bob's exact live Fib plan.
    base=dict(version=VERSION,scope="historical-reference-close-proxy",
              liveBaselineReplicated=False,productNetValidated=False,realOrders=False,
              costsIncluded=False,horizonMinutes=HOLD,caseCap=MAX_CASES,
              cases=0,skippedGaps=0,skippedPlans=0,arms={})
    data={k:[] for k in ARMS}
    i=max(614,len(rows)*2//3)
    while i+HOLD<len(rows) and len(data[ARMS[0]])<MAX_CASES:
        side=lab.signal("momentum",i,rows,features)
        if not side:
            i+=1
            continue
        # End at the last completed 15m bucket, at or before entry.
        at=rows[i]["openTime"]+lab.MINUTE
        aligned=at-at%(15*lab.MINUTE)
        end=i+1-(at-aligned)//lab.MINUTE
        history=rows[end-600:end]
        follow=rows[i+1:i+1+HOLD]
        evidence=rows[end-600:i+1+HOLD]
        if len(history)!=600 or len(follow)!=HOLD or any(
                b["openTime"]-a["openTime"]!=lab.MINUTE for a,b in zip(evidence,evidence[1:])):
            base["skippedGaps"]+=1
            i+=1
            continue
        entry=rows[i]["close"]
        levels={k:plan(history,entry,side,m) for k,m in zip(ARMS,(15,5,1))}
        if any(v is None for v in levels.values()):
            base["skippedPlans"]+=1
            i+=1
            continue
        for k in ARMS:
            data[k].append(outcome(follow,entry,side,levels[k]))
        i+=HOLD+1
    n=len(data[ARMS[0]])
    base.update(cases=n,status="descriptive_only" if n else "insufficient_paired_cases")
    for k,items in data.items():
        base["arms"][k]=dict(cases=n,meanGrossReferenceMovePct=sum(x["move"] for x in items)/n if n else None,
            meanGivebackPct=sum(x["giveback"] for x in items)/n if n else None,
            meanMaePct=sum(x["mae"] for x in items)/n if n else None,
            meanMinutes=sum(x["minutes"] for x in items)/n if n else None,
            stops=sum(x["reason"]=="stop" for x in items),
            targets=sum(x["reason"]=="target" for x in items))
    return base
