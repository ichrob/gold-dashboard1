"""One-factor indicator research on common reserved reference-price windows.

Higher-frame bars are research aggregates of complete source minutes, never
represented as original provider higher-frame candles.
"""
import statistics

import gold_intraday_research as lab

VERSION="gold-indicator-ablation-v1"
FRAMES=(5,15,30,60)
FILTERS=("macd","adx_dmi","bollinger")+tuple("tf_"+str(t) for t in FRAMES)
HOLD=60


def indicators(rows):
    """Closed-bar MACD, Wilder ADX/DMI, Bollinger and complete aligned frames."""
    out=[]
    fast=slow=signal=None
    tr=pdm=mdm=adx=0.
    count=0
    dx_count=0
    closes=[]
    frames={t:dict(bucket=None,minutes=0,first=None,last=None,history=[]) for t in FRAMES}
    previous=None
    for b in rows:
        at=b["openTime"]
        c=b["close"]
        if previous is None or at-previous["openTime"]!=lab.MINUTE:
            fast=slow=signal=None
            tr=pdm=mdm=adx=0.
            count=dx_count=0
            closes=[]
            frames={t:dict(bucket=None,minutes=0,first=None,last=None,history=[]) for t in FRAMES}
        count+=1
        fast=c if fast is None else fast+(c-fast)*2/13
        slow=c if slow is None else slow+(c-slow)*2/27
        macd=fast-slow
        signal=macd if signal is None else signal+(macd-signal)*2/10
        if count>1:
            up=b["high"]-previous["high"]
            down=previous["low"]-b["low"]
            ranges=(max(b["high"]-b["low"],abs(b["high"]-previous["close"]),
                        abs(b["low"]-previous["close"])),
                    up if up>max(0,down) else 0.,down if down>max(0,up) else 0.)
            if count<=15:
                tr+=ranges[0];pdm+=ranges[1];mdm+=ranges[2]
            else:
                tr=tr-tr/14+ranges[0];pdm=pdm-pdm/14+ranges[1];mdm=mdm-mdm/14+ranges[2]
            if count>=15:
                dx=100*abs(pdm-mdm)/(pdm+mdm) if pdm+mdm else 0.
                dx_count+=1
                adx=adx+dx if dx_count<=14 else adx+(dx-adx)/14
                if dx_count==14:
                    adx/=14
        closes=(closes+[c])[-20:]
        mean=statistics.mean(closes)
        sd=statistics.pstdev(closes)
        result=dict(macd=(1 if macd>signal else -1 if macd<signal else 0) if count>=35 else None,
                    adx_dmi=(1 if pdm>mdm else -1 if mdm>pdm else 0) if dx_count>=14 and adx>=20 and tr>0
                        else 0 if dx_count>=14 else None,
                    bollinger=(1 if mean<c<=mean+2*sd else -1 if mean-2*sd<=c<mean else 0)
                        if count>=20 else None)
        for t,state in frames.items():
            step=t*lab.MINUTE
            bucket=at//step*step
            if bucket!=state["bucket"]:
                state.update(bucket=bucket,minutes=0,first=at,last=None)
            state["minutes"]+=1
            state["last"]=at
            if at+lab.MINUTE==bucket+step:
                if state["first"]==bucket and state["minutes"]==t:
                    state["history"]=(state["history"]+[c])[-3:]
                else:
                    state["history"]=[]
            h=state["history"]
            result["tf_"+str(t)]=(1 if h[0]<h[1]<h[2] else -1 if h[0]>h[1]>h[2] else 0) if len(h)==3 else None
        out.append(result)
        previous=b
    return out


def _summary(values):
    return dict(cases=len(values),positive=sum(v>0 for v in values),
                negative=sum(v<0 for v in values),
                meanNetPct=100*statistics.mean(values) if values else None,
                additiveNetPct=100*sum(values))


def study(raw):
    rows=lab.normalize(raw)
    f=lab.features(rows)
    features=indicators(rows)
    groups={name:dict(accepted=[],rejected=[],unknown=0,missingOutcome=0)
            for name in FILTERS}
    i=max(lab.WARMUP,len(rows)*2//3)
    candidates=0
    while i+HOLD<len(rows):
        side=lab.signal("momentum",i,rows,f)
        if not side:
            i+=1
            continue
        candidates+=1
        outcome=lab.outcome(rows,f,i,side,HOLD,"fixed_time",cost_bps=8)
        for name,g in groups.items():
            v=features[i][name]
            if v is None:
                g["unknown"]+=1
            elif outcome is None:
                g["missingOutcome"]+=1
            else:
                g["accepted" if v==side else "rejected"].append(outcome["net"])
        i+=HOLD+1
    return dict(version=VERSION,candidates=candidates,
                status="descriptive_only" if candidates>=30 else "insufficient_evidence",
                indicators={name:dict(accepted=_summary(g["accepted"]),
                  rejected=_summary(g["rejected"]),unknown=g["unknown"],
                  missingOutcome=g["missingOutcome"]) for name,g in groups.items()},
                note="Fixed individual filters on identical candidate windows; descriptive assumed-cost reference model only. Higher-frame values use complete aligned minute aggregates.",
                productNetValidated=False,automaticOrder=False,liveRuleChanged=False)
