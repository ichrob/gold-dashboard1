"""Bounded historical replay of Bob's existing partial backtest rule.

Imports only pure functions from backtest.py, not the production worker.
The source is a common historical CFD bid proxy, not the original live
decision bundle. Full aligned 5/15/60/240m bars, no incomplete bucket or
future bar. Common exploratory 180m hold/risk/cost model is a deliberate
departure from the old backtest's unlimited holding and R-accounting.
"""
import argparse
from collections import deque, Counter
from datetime import datetime, timezone
import json
import math
import os

import backtest as original
import bob_long_history_cost_study as source_prefix
import bob_long_history_mtf_study as mtf
import bob_long_history_segments as segments
import bob_sepaul_development_pilot as source
from bob_long_history_audit import digest

VERSION = "bob-2580-existing-partial-rule-v1"
MINUTE = 60000
FRAMES = (5,15,60,240)
COSTS = mtf.COSTS


class Frame:
    def __init__(self, minutes):
        self.minutes = minutes
        self.period = minutes*MINUTE
        self.bars = deque(maxlen=220)
        self.bucket = None
        self.count = 0
        self.last = None
        self.completed = 0
        self.incomplete = 0
        self.direction = "NEUTRAL"
        self.ready = False
        self.closed_at = None

    def reset(self, row, k):
        if self.bucket is not None and 0 < self.count < self.minutes:
            self.incomplete += 1
        self.bucket = k
        self.count = 0
        self.first = row["openTime"]
        self.high = row["high"]
        self.low = row["low"]
        self.open = row["open"]

    def add(self, row):
        t = row["openTime"]
        if self.last is not None and t <= self.last:
            raise ValueError("non-increasing input")
        k = t//self.period
        if self.bucket != k or (self.last is not None and t != self.last+MINUTE):
            self.reset(row,k)
        self.last = t
        self.count += 1
        self.high = max(self.high,row["high"])
        self.low = min(self.low,row["low"])
        if t+MINUTE != (k+1)*self.period:
            return False
        if self.first != k*self.period or self.count != self.minutes:
            return False
        self.bars.append(dict(openTime=k*self.period,open=self.open,
                              high=self.high,low=self.low,close=row["close"],isOpen=False))
        self.completed += 1
        self.closed_at = t+MINUTE
        self.direction,self.ready = original.tf_score(list(self.bars))
        return True

    def available(self, asof):
        # Never treat a previous complete frame as fresh if the newest
        # expected UTC bucket was incomplete or not observed.
        return (self.ready and self.closed_at is not None
                and self.closed_at == (asof//self.period)*self.period)


def rule(frames, asof):
    if not all(f.available(asof) for f in frames.values()):
        return 0,"incomplete_or_stale_mtf"
    d={k:f.direction for k,f in frames.items()}
    if d[240]==d[60]=="LONG" and d[15]!="SHORT" and d[5]=="LONG":
        return 1,"directional_partial_rule"
    if d[240]==d[60]=="SHORT" and d[15]!="LONG" and d[5]=="SHORT":
        return -1,"directional_partial_rule"
    return 0,"neutral_partial_rule"


class Account(mtf.Variant):
    def __init__(self):
        super().__init__()
        self.rejected = Counter()
        self.decisions = Counter()

    def advance(self, row, frames, decision):
        t=row["openTime"]
        day=t//(1440*MINUTE)
        if self.day!=day:
            self.day=day
            self.day_entries=0
        if self.pending is not None:
            scheduled,direction,bars=self.pending
            self.pending=None
            if t!=scheduled:
                self.cancelled_gap_entries+=1
            elif self.day_entries>=mtf.MAX_TRADES_PER_DAY:
                self.rejected["daily_cap"]+=1
            else:
                side="LONG" if direction==1 else "SHORT"
                entry=row["open"]
                stop,target=original.stop_target(bars,entry,side)
                distance=abs(entry-stop) if stop is not None else 0
                if not math.isfinite(distance) or distance<=0 or direction*(entry-stop)<=0:
                    self.rejected["invalid_stop"]+=1
                elif not math.isclose(direction*(target-entry),2*distance,rel_tol=1e-8,abs_tol=1e-8):
                    raise ValueError("original target differs from 2R model")
                elif 2*distance < mtf.GATE_MULTIPLE*2*mtf.GATE_COST*entry/10000:
                    self.rejected["cost_gate"]+=1
                else:
                    self.pos=(entry,distance,direction,t)
                    self.entries+=1
                    self.day_entries+=1
        if self.pos is not None:
            result=mtf.exit_on_bar(self.pos,row)
            if result:
                self.close(*result)
        if decision is None:
            return
        d,reason=decision
        self.decisions[reason]+=1
        hour=(t+MINUTE)//(60*MINUTE)%24
        if not d:
            return
        if self.pos is not None or not mtf.ENTRY_START<=hour<mtf.ENTRY_END:
            self.rejected["position_or_time"]+=1
            return
        if self.day_entries>=mtf.MAX_TRADES_PER_DAY:
            self.rejected["daily_cap"]+=1
            return
        self.pending=(t+MINUTE,d,list(frames[5].bars))

    def report(self):
        r=super().report()
        r["decisions"]=dict(self.decisions)
        r["rejected"]=dict(self.rejected)
        return r


def score(raw):
    mtf.guard()
    frames={n:Frame(n) for n in FRAMES}
    accounts={name:Account() for name in segments.STAGES}
    counts={name:0 for name in accounts}
    last=None
    upper=segments.STAGES["validation"][1]
    for row in raw:
        t=row["openTime"]
        if type(t) is not int or t<0 or t%MINUTE or (last is not None and t<=last):
            raise ValueError("invalid or non-increasing minute")
        if t>=upper:
            raise ValueError("holdout input refused")
        if (row.get("instrument")!="XAU/USD" or row.get("source")!=source.SOURCE or
                row.get("isOpen") is not False or row.get("estimated") is True):
            raise ValueError("original closed single-source rows required")
        o,h,l,c=(row[k] for k in ("open","high","low","close"))
        if not all(type(x) in (int,float) and math.isfinite(x) and x>0 for x in (o,h,l,c)) or not l<=min(o,c)<=max(o,c)<=h:
            raise ValueError("invalid OHLC")
        gap=last is not None and t!=last+MINUTE
        last=t
        completed={n:f.add(row) for n,f in frames.items()}
        decision=rule(frames,t+MINUTE) if completed[5] else None
        for name,(start,stop) in segments.STAGES.items():
            if start<=t<stop:
                counts[name]+=1
                account=accounts[name]
                if gap:
                    account.gap(row)
                account.advance(row,frames,decision)
                break
    return dict(version=VERSION,counts=counts,
                frames={str(n):dict(completed=f.completed,incomplete=f.incomplete,
                                    retainedBars=len(f.bars)) for n,f in frames.items()},
                results={n:a.report() for n,a in accounts.items()},
                assumptions=dict(frameMinutes=list(FRAMES),warmupClosedBars=200,
                    maxFrameHistory=220,maxHoldMinutes=mtf.HOLD,
                    initialRiskFraction=mtf.RISK,maxEntriesPerUTCDay=mtf.MAX_TRADES_PER_DAY,
                    entryHoursUTC=[mtf.ENTRY_START,mtf.ENTRY_END],
                    costBpsPerSide=list(COSTS),stop="existing backtest.stop_target on closed 5m bars",
                    target="2R",gapPolicy="first observed reopening bid proxy"),
                originalPartialBacktestRule=True,exactLiveBobBaselineValidated=False,
                gapCalendarVerified=False,validationReused=True,holdoutScored=False,
                productNetValidated=False,productionApproved=False,automaticOrder=False,
                liveRuleChanged=False)


def main():
    mtf.guard()
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("archive")
    a=p.parse_args()
    with open(a.archive,"rb") as f:
        _,proof=source.inspect(f,source.SHA256,source.ARCHIVE_BYTES,source.ROW_COUNT,
                               source.FIRST,source.LAST)
        result=score(source_prefix.verified_prefix(f))
        if digest(f)!=source.SHA256:
            raise ValueError("archive changed during study")
    print(json.dumps(dict(status="existing_bob_partial_rule_exploration_only",
                    sourceProof=proof,sourceSha256=source.SHA256,
                    attribution="Sepaul Research, CC BY 4.0",
                    upstreamCommit=source.UPSTREAM,report=result),
                    sort_keys=True,allow_nan=False))


if __name__=="__main__":
    main()
