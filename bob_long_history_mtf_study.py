"""Causal, bounded external MTF and turnover-control hypotheses.

A comparison on reused 2021–24 development data. No live signal, broker
integration, independent holdout, or claim that CFDs match DEGIRO products.
"""
import argparse
from collections import deque
from datetime import datetime, timezone
import json
import math
import os

import bob_long_history_cost_study as baseline
import bob_long_history_segments as segments
import bob_long_history_strategies as extras
import bob_sepaul_development_pilot as source
import gold_intraday_research as lab
from bob_long_history_audit import digest

VERSION = "bob-long-history-mtf-v1"
MINUTE = 60000
HOLD = 180
COSTS = (0,1,2,4,8,24)
RISK = .0025
MAX_TRADES_PER_DAY = 3
GATE_COST = 2
GATE_MULTIPLE = 4
# UTC entry window is a research assumption, not the broker's calendar.
ENTRY_START = 7
ENTRY_END = 17
VARIANTS = tuple((name,mtf) for name in ("trend","trend_pullback","fibonacci")
                 for mtf in (False,True))


def guard():
    if any(k in os.environ for k in ("RENDER","RENDER_SERVICE_ID","RENDER_EXTERNAL_URL")):
        raise ValueError("external executor required")


def frames(rows,minutes):
    """Only exactly complete UTC buckets, usable at the final minute's close.

    Reset at natural discontinuities by calling separately for each segment.
    Short 3/8 EMAs and five completed-bar true ranges are pilot assumptions,
    NOT a surrogate for fully warmed 20/50/200 higher-timeframe indicators.
    """
    if minutes not in (30,60):
        raise ValueError("unsupported frame")
    interval=minutes*MINUTE
    bucket=None
    last=None
    fast=slow=previous=None
    tr=deque(maxlen=5)
    complete=0
    n=0
    result=[]
    for row in rows:
        t=row["openTime"]
        k=t//interval
        if k!=bucket:
            bucket=k
            first=t
            n=0
            high=row["high"]
            low=row["low"]
        high=max(high,row["high"])
        low=min(low,row["low"])
        n+=1
        if t+MINUTE==(k+1)*interval and first==k*interval and n==minutes:
            close=row["close"]
            tr.append(high-low if previous is None else
                      max(high-low,abs(high-previous),abs(low-previous)))
            previous=close
            fast=close if fast is None else fast+.5*(close-fast)
            slow=close if slow is None else slow+(2/9)*(close-slow)
            complete+=1
            if complete>=8:
                direction=(fast>slow)-(fast<slow)
                last=(direction,sum(tr)/len(tr),t+MINUTE)
        result.append(last)
    return result


def sized_return(entry,exit_price,direction,stop_distance,cost):
    # Risk at initial stop INCLUDING assumed two-sided costs, no leverage.
    friction=2*cost/10000
    fraction=min(1.,RISK/(stop_distance/entry+friction))
    return fraction*(direction*(exit_price-entry)/entry-friction)


def exit_on_bar(pos,row):
    entry,distance,direction,opened=pos
    stop=entry-direction*distance
    target=entry+direction*2*distance
    adverse=row["low"] if direction==1 else row["high"]
    favorable=row["high"] if direction==1 else row["low"]
    if direction*(adverse-stop)<=0:
        price=min(stop,row["open"]) if direction==1 else max(stop,row["open"])
        return price,"stop"
    if direction*(favorable-target)>=0:
        return target,"target"
    if row["openTime"]+MINUTE-opened>=HOLD*MINUTE:
        return row["close"],"time"
    return None


class Variant:
    def __init__(self):
        self.pos=None
        self.pending=None
        self.day=None
        self.day_entries=0
        self.entries=0
        self.gap_exits=0
        self.cancelled_gap_entries=0
        self.reasons={}
        self.rejected={"trend_filter":0,"cost_gate":0,"daily_cap":0}
        self.stats={c:baseline.Stats() for c in COSTS}

    def close(self,price,reason):
        entry,distance,direction,_=self.pos
        if not math.isfinite(price) or price<=0:
            raise ValueError("invalid exit price")
        for cost,s in self.stats.items():
            s.add(sized_return(entry,price,direction,distance,cost),0)
        self.reasons[reason]=self.reasons.get(reason,0)+1
        self.gap_exits+=reason=="gap_reopen_proxy"
        self.pos=None

    def gap(self,row):
        if self.pos is not None:
            self.close(row["open"],"gap_reopen_proxy")
        if self.pending is not None:
            self.cancelled_gap_entries+=1
            self.pending=None

    def step(self,row,signal,frame30,frame60,mtf):
        t=row["openTime"]
        day=t//(1440*MINUTE)
        if self.day!=day:
            self.day=day
            self.day_entries=0
        if self.pending is not None:
            scheduled,direction,distance=self.pending
            self.pending=None
            if scheduled!=t:
                self.cancelled_gap_entries+=1
            elif self.day_entries<MAX_TRADES_PER_DAY:
                self.pos=(row["open"],distance,direction,t)
                self.entries+=1
                self.day_entries+=1
        if self.pos is not None:
            exit_result=exit_on_bar(self.pos,row)
            if exit_result:
                self.close(*exit_result)
        hour=(t+MINUTE)//(60*MINUTE)%24
        if self.pos is not None or not signal or not ENTRY_START<=hour<ENTRY_END:
            return
        if frame30 is None or frame60 is None:
            return
        if mtf and not (signal==frame30[0]==frame60[0]):
            self.rejected["trend_filter"]+=1
            return
        distance=frame30[1]
        if distance<=0 or 2*distance<GATE_MULTIPLE*2*GATE_COST*row["close"]/10000:
            self.rejected["cost_gate"]+=1
            return
        if self.day_entries>=MAX_TRADES_PER_DAY:
            self.rejected["daily_cap"]+=1
            return
        self.pending=(t+MINUTE,signal,distance)

    def report(self):
        result={}
        for c,s in self.stats.items():
            r=s.report()
            r.pop("grossBreakEvenBpsPerSide")
            result[str(c)]=r
        return dict(entries=self.entries,closedTrades=sum(self.reasons.values()),
                    unresolvedPosition=self.pos is not None,
                    unfilledAtCohortEnd=self.pending is not None,
                    cancelledGapEntries=self.cancelled_gap_entries,
                    gapExits=self.gap_exits,exitReasons=self.reasons,
                    rejected=self.rejected,costResults=result)


def score(raw):
    guard()
    states={stage:{(name,mtf):Variant() for name,mtf in VARIANTS} for stage in segments.STAGES}
    counts={stage:dict(bars=0,segments=0) for stage in states}
    for batch in segments.sessions(raw):
        if batch[0]["openTime"]>=segments.STAGES["validation"][1]:
            break
        for stage,(start,stop) in segments.STAGES.items():
            if batch[-1]["openTime"]<start or batch[0]["openTime"]>=stop:
                continue
            rows=lab.normalize([r for r in batch if r["openTime"]<stop])
            left=next(i for i,r in enumerate(rows) if r["openTime"]>=start)
            counts[stage]["bars"]+=len(rows)-left
            counts[stage]["segments"]+=1
            f=lab.features(rows)
            m30=frames(rows,30)
            m60=frames(rows,60)
            group=states[stage]
            for state in group.values():
                state.gap(rows[left])
            for i in range(left,len(rows)):
                row=rows[i]
                for name in ("trend","trend_pullback","fibonacci"):
                    d=0
                    if i>=lab.WARMUP:
                        d=(extras.signal(name,i,rows,f) if name in extras.EXTRA
                           else lab.signal(name,i,rows,f,1))
                    for mtf in (False,True):
                        group[name,mtf].step(row,d,m30[i],m60[i],mtf)
    return dict(version=VERSION,counts=counts,
                status="reused_development_validation_descriptive_only",
                results={stage:{name+("_mtf" if mtf else "_control"):state.report()
                                for (name,mtf),state in group.items()}
                         for stage,group in states.items()},
                assumptions=dict(maxEntriesPerUTCDay=MAX_TRADES_PER_DAY,
                                 entryHoursUTC=[ENTRY_START,ENTRY_END],
                                 initialRiskFraction=RISK,maxNotionalFraction=1.,
                                 maxHoldMinutes=HOLD,stop="1x 30m ATR(5)",
                                 target="2x initial stop distance",
                                 higherFrameEma=[3,8],costBpsPerSide=list(COSTS),
                                 gateCostBpsPerSide=GATE_COST,gateMultiple=GATE_MULTIPLE),
                metricKind="risk-sized hypothetical CFD bid proxy; gap reopen exits not executable fill proof",
                validationReused=True,holdoutScored=False,strategySelected=False,
                productNetValidated=False,fullHistoryAccepted=False,
                liveRuleChanged=False,automaticOrder=False)


def main():
    guard()
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("archive")
    a=p.parse_args()
    with open(a.archive,"rb") as stream:
        _,proof=source.inspect(stream,source.SHA256,source.ARCHIVE_BYTES,source.ROW_COUNT,
                               source.FIRST,source.LAST)
        report=score(baseline.verified_prefix(stream))
        if digest(stream)!=source.SHA256:
            raise ValueError("archive changed during study")
    print(json.dumps(dict(status="mtf_turnover_research_only",sourceProof=proof,
                          attribution="Sepaul Research, CC BY 4.0",
                          upstreamCommit=source.UPSTREAM,report=report),
                     sort_keys=True,allow_nan=False))


if __name__=="__main__":
    main()
