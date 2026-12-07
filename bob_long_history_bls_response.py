"""Offline exploratory response study at scheduled BLS CPI/employment releases.

The dated public calendars record scheduled publication, not verified arrival
timestamps or release surprises. No revised economic values, future prices,
broker execution, true volume, production decision or independent holdout.
"""
import argparse
from bisect import bisect_right
from collections import Counter
from datetime import datetime, timezone
import json
import math
from zoneinfo import ZoneInfo

import bob_long_history_tick_anchor as archive
import bob_long_history_cost_study as costs
import bob_long_history_mtf_study as mtf
import bob_long_history_segments as segments
import bob_sepaul_development_pilot as source

VERSION="bob-bls-scheduled-response-v1"
MINUTE=60000
PRE=30
DELAYS=(5,15)
FRICTION=(1,2,8,24)
ET=ZoneInfo("America/New_York")
# Transcribed release days (not reference months) from the archived annual
# BLS calendars, each at 08:30 America/New_York.
DATES={
    2022:{"cpi":(12,10,10,12,11,10,13,10,13,13,10,13),
          "employment":(7,4,4,1,6,3,8,5,2,7,4,2)},
    2023:{"cpi":(12,14,14,12,10,13,12,10,13,12,14,12),
          "employment":(6,3,10,7,5,2,7,4,1,6,3,8)},
    2024:{"cpi":(11,13,12,10,15,12,11,14,11,10,13,11),
          "employment":(5,2,8,5,3,7,5,2,6,4,1,6)}
}


def events():
    result=[]
    for year,groups in DATES.items():
        for kind,days in groups.items():
            if len(days)!=12:
                raise ValueError("calendar month count")
            for month,day in enumerate(days,1):
                local=datetime(year,month,day,8,30,tzinfo=ET)
                result.append(dict(kind=kind,scheduledAt=int(local.timestamp())*1000,
                                   localDate=local.date().isoformat(),
                                   calendar="https://www.bls.gov/schedule/%d/home.htm"%year))
    return sorted(result,key=lambda v:v["scheduledAt"])


def collect(raw,calendar):
    """Bounded event windows; no scoring beyond the frozen 2024 boundary."""
    archive.guard()
    if not 1<=len(calendar)<=72:
        raise ValueError("calendar budget")
    ts=[e["scheduledAt"] for e in calendar]
    starts=[t-PRE*MINUTE for t in ts]
    ends=[t+(max(DELAYS)+1+mtf.HOLD)*MINUTE for t in ts]
    start,stop=segments.STAGES["development"][0],segments.STAGES["validation"][1]
    if any(not start<=a<b<=stop for a,b in zip(starts,ends)) or any(ends[i]>starts[i+1] for i in range(len(ts)-1)):
        raise ValueError("overlapping or out-of-cohort event windows")
    result=[{} for _ in ts]
    last=None
    for row in raw:
        t=row["openTime"]
        if type(t) is not int or t%MINUTE or (last is not None and t<=last):
            raise ValueError("non-increasing or invalid price time")
        last=t
        if t>=stop:
            raise ValueError("holdout row reached event scorer")
        i=bisect_right(starts,t)-1
        if i>=0 and t<ends[i]:
            if (row.get("source")!=source.SOURCE or row.get("instrument")!="XAU/USD"
                    or row.get("isOpen") is not False or row.get("estimated") is True):
                raise ValueError("wrong source or unclosed row")
            o,h,l,c=[row[k] for k in ("open","high","low","close")]
            if not all(type(v) in (float,int) and math.isfinite(v) and v>0 for v in (o,h,l,c)) or not l<=min(o,c)<=max(o,c)<=h:
                raise ValueError("bad OHLC")
            result[i][t]=row
    return result


def decide(window,t,delay):
    """Signal uses only closed pre-release and reaction minutes."""
    if delay not in DELAYS:
        raise ValueError("unknown reaction delay")
    needed=[t+i*MINUTE for i in range(-PRE,delay)]
    if any(k not in window for k in needed):
        return None,"missing_pre_or_reaction"
    pre=[window[k] for k in needed[:PRE]]
    atr=sum(max(pre[i]["high"]-pre[i]["low"],
                abs(pre[i]["high"]-pre[i-1]["close"]),
                abs(pre[i]["low"]-pre[i-1]["close"])) for i in range(1,PRE))/(PRE-1)
    change=window[t+(delay-1)*MINUTE]["close"]-pre[-1]["close"]
    if atr<=0 or abs(change)<2*atr:
        return None,"weak_reaction"
    # One whole extra minute of latency after observation closes.
    # Distance frozen without using entry or any later prices.
    return ((1 if change>0 else -1),max(3*atr,abs(change)/2),t+(delay+1)*MINUTE),None


def trade(window,t,delay,inverse=False):
    signal,reason=decide(window,t,delay)
    if signal is None:
        return dict(status=reason)
    direction,distance,entry_at=signal
    if inverse:
        direction=-direction
    if entry_at not in window:
        return dict(status="missing_entry")
    entry=window[entry_at]["open"]
    pos=(entry,distance,direction,entry_at)
    end=entry_at+mtf.HOLD*MINUTE
    expected=entry_at
    for stamp in sorted(k for k in window if entry_at<=k<end):
        row=window[stamp]
        if stamp!=expected:
            exit_result=(row["open"],"gap_reopen_proxy")
        else:
            exit_result=mtf.exit_on_bar(pos,row)
        if exit_result:
            price,reason=exit_result
            return dict(status="closed",reason=reason,entryAt=entry_at,
                        exitBarAt=stamp,returns={str(c):mtf.sized_return(entry,price,direction,distance,c) for c in FRICTION})
        expected+=MINUTE
    return dict(status="unresolved_after_entry",entryAt=entry_at)


def score(raw,calendar):
    windows=collect(raw,calendar)
    groups={}
    for event,window in zip(calendar,windows):
        stage="development" if event["scheduledAt"]<segments.STAGES["validation"][0] else "reused_2024"
        for delay in DELAYS:
            for inverse in (False,True):
                name=f"{delay}min_"+("reversal" if inverse else "continuation")
                group=groups.setdefault(stage,{}).setdefault(event["kind"],{}).setdefault(
                    name,dict(events=0,status=Counter(),exits=Counter(),
                              metrics={str(c):costs.Stats() for c in FRICTION}))
                group["events"]+=1
                res=trade(window,event["scheduledAt"],delay,inverse)
                group["status"][res["status"]]+=1
                if res["status"]=="closed":
                    group["exits"][res["reason"]]+=1
                    for c,v in res["returns"].items():
                        group["metrics"][c].add(v,0)
    return {stage:{kind:{name:dict(events=v["events"],status=dict(v["status"]),
                                   exitReasons=dict(v["exits"]),
                                   costResults={c:{k:x for k,x in m.report().items() if k!="grossBreakEvenBpsPerSide"} for c,m in v["metrics"].items()})
                           for name,v in group.items()} for kind,group in kinds.items()} for stage,kinds in groups.items()}


def main():
    archive.guard()
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("archive")
    a=p.parse_args()
    calendar=events()
    inv=archive.GapInventory()
    with open(a.archive,"rb") as f:
        report=score(archive.source_prefix(f,inv),calendar)
    if inv.bars!=source.ROW_COUNT:
        raise ValueError("source verification incomplete")
    print(json.dumps(dict(status="scheduled_bls_response_exploration_only",version=VERSION,
                          sourceSha256=source.SHA256,upstreamCommit=source.UPSTREAM,
                          attribution="Sepaul Research, CC BY 4.0; scheduled dates from US BLS",
                          calendarSources=sorted({e["calendar"] for e in calendar}),
                          eventCount=len(calendar),timeBasis="scheduled 08:30 America/New_York, not arrival proof",
                          reactionMinutes=list(DELAYS),entryLatencyMinutes=1,
                          costBpsPerSide=list(FRICTION),riskFraction=mtf.RISK,
                          results=report,actualReleaseArrivalVerified=False,
                          economicSurpriseAvailable=False,calendarCoverageComplete=False,
                          trueNewsStrategyValidated=False,validationReused=True,
                          holdoutScored=False,productNetValidated=False,
                          productionApproved=False,liveRuleChanged=False,automaticOrder=False),
                     sort_keys=True,allow_nan=False))


if __name__=="__main__":
    main()
