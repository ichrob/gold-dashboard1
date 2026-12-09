"""External source-gap inventory and paired tick-weighted price-anchor research.

Tick count is quote-update activity, NOT traded volume. Neither anchor is
true exchange VWAP. Reused 2021-24 cohorts are exploratory; 2025/26 returns
remain inaccessible to the scoring pipeline. No calendar, order or live gate.
"""
import argparse
import csv
import json
import math
import os
import zipfile
from collections import Counter
from datetime import datetime, timezone
from pathlib import PurePosixPath

import bob_long_history_mtf_study as mtf
import bob_long_history_segments as segments
import bob_sepaul_development_pilot as source
import gold_intraday_research as lab
from bob_long_history_audit import digest

VERSION="bob-2580-tick-anchor-v1"
MINUTE=60000
DAY=1440*MINUTE
ANCHOR_WARMUP=30


def guard():
    if any(k in os.environ for k in ("RENDER","RENDER_SERVICE_ID","RENDER_EXTERNAL_URL")):
        raise ValueError("external executor required")


class GapInventory:
    def __init__(self):
        self.first=self.last=None
        self.bars=0
        self.gaps=0
        self.unobserved=0
        self.longest=0
        self.by_year={}
        self.lengths=Counter()
        self.zero_ticks=0

    def add(self,t,ticks):
        if type(t) is not int or t<0 or t%MINUTE or type(ticks) is not int or ticks<0:
            raise ValueError("invalid minute or tick count")
        year=str(datetime.fromtimestamp(t/1000,timezone.utc).year)
        row=self.by_year.setdefault(year,dict(bars=0,gapTransitionsEndingHere=0,
                                               unobservedBetweenBarsEndingHere=0,zeroTickBars=0))
        row["bars"]+=1
        row["zeroTickBars"]+=ticks==0
        self.zero_ticks+=ticks==0
        self.bars+=1
        if self.last is not None:
            delta=t-self.last
            if delta<=0:
                raise ValueError("non-increasing timestamp")
            if delta>MINUTE:
                missing=delta//MINUTE-1
                self.gaps+=1
                self.unobserved+=missing
                self.longest=max(self.longest,missing)
                row["gapTransitionsEndingHere"]+=1
                row["unobservedBetweenBarsEndingHere"]+=missing
                label=("1" if missing==1 else "2-5" if missing<=5 else
                       "6-60" if missing<=60 else "61-1440" if missing<=1440 else ">1440")
                self.lengths[label]+=1
        self.first=t if self.first is None else self.first
        self.last=t

    def report(self):
        return dict(observedBars=self.bars,firstOpenTime=self.first,lastOpenTime=self.last,
                    observedGapTransitions=self.gaps,unobservedWallClockMinutes=self.unobserved,
                    longestUnobservedWallClockMinutes=self.longest,gapLengthCounts=dict(self.lengths),
                    byUTCYear=self.by_year,zeroTickBars=self.zero_ticks,
                    independentCalendarVerified=False,missingTradingMinutes=None,
                    fullHistoryAccepted=False,
                    warning="Wall-clock gaps include planned market closures; not missing trading bars.")


def source_prefix(stream,inventory):
    """Verify pinned archive and stream only pre-2025 price/tick rows to scorer.

    Exhausting the generator also scans later timestamp/volume metadata and
    validates source length; it never yields held-out prices to a model.
    """
    guard()
    if os.fstat(stream.fileno()).st_size!=source.ARCHIVE_BYTES or digest(stream)!=source.SHA256:
        raise ValueError("source hash or byte count mismatch")
    stop=segments.STAGES["validation"][1]
    with zipfile.ZipFile(stream) as archive:
        entries=archive.infolist()
        if len(entries)>32 or sum(x.file_size for x in entries)>600_000_000:
            raise ValueError("archive budget exceeded")
        matches=[x for x in entries if PurePosixPath(x.filename).name=="xauusd_m1.csv"]
        if len(matches)!=1:
            raise ValueError("ambiguous M1 source")
        with archive.open(matches[0]) as f:
            if next(csv.reader([f.readline(513).decode("utf-8-sig").strip()]))!=source.HEADER:
                raise ValueError("source schema changed")
            first=last=None
            while True:
                line=f.readline(513)
                if not line:
                    break
                if len(line)>512:
                    raise ValueError("oversized row")
                cols=next(csv.reader([line.decode("ascii").strip()]))
                if len(cols)!=8 or not source.TIME.fullmatch(cols[0]):
                    raise ValueError("invalid source timestamp")
                if any(not s.isascii() or not s.isdigit() for s in cols[5:]) or int(cols[7])!=0:
                    raise ValueError("unexpected tick/spread/real volume")
                t=int(datetime.fromisoformat(cols[0]).replace(tzinfo=timezone.utc).timestamp())*1000
                ticks=int(cols[5])
                inventory.add(t,ticks)
                if inventory.bars>source.ROW_COUNT:
                    raise ValueError("source count exceeds manifest")
                first=cols[0] if first is None else first
                last=cols[0]
                if t>=stop:
                    continue
                o,h,l,c=map(float,cols[1:5])
                if not all(math.isfinite(v) and v>0 for v in (o,h,l,c)) or not l<=min(o,c)<=max(o,c)<=h:
                    raise ValueError("invalid OHLC")
                yield dict(instrument="XAU/USD",source=source.SOURCE,openTime=t,
                           open=o,high=h,low=l,close=c,isOpen=False,estimated=False,ticks=ticks)
    if inventory.bars!=source.ROW_COUNT or first!=source.FIRST or last!=source.LAST or digest(stream)!=source.SHA256:
        raise ValueError("source completeness or integrity mismatch")


def anchors(rows):
    """Quote-count-weighted vs equal-weight typical bid prices.

    Both use identical observations and restart on UTC-day/gap/zero-tick
    boundaries; no future observations, no zero-volume fabrication.
    """
    day=last=None
    n=0
    tw=weighted=plain=0.
    output=[]
    for row in rows:
        t=row["openTime"]
        tick=row["ticks"]
        if type(tick) is not int or tick<0:
            raise ValueError("invalid tick count")
        if day!=t//DAY or (last is not None and t-last!=MINUTE) or tick==0:
            n=0
            tw=weighted=plain=0.
        day=t//DAY
        last=t
        if tick==0:
            output.append(None)
            continue
        p=(row["high"]+row["low"]+row["close"])/3
        n+=1
        tw+=tick
        weighted+=p*tick
        plain+=p
        output.append((weighted/tw,plain/n) if n>=ANCHOR_WARMUP else None)
    return output


def signal(i,rows,f,a,kind):
    if i<lab.WARMUP or not f[i] or not a[i] or not a[i-1]:
        return 0
    if rows[i]["openTime"]//DAY!=rows[i-1]["openTime"]//DAY:
        return 0
    col=0 if kind=="tick_weighted" else 1
    d=f[i]["trend"]
    if not d or f[i]["mom"]*d<=0:
        return 0
    prev=d*(rows[i-1]["close"]-a[i-1][col])
    now=d*(rows[i]["close"]-a[i][col])
    return d if prev<=0<now<=1.5*f[i]["atr"] else 0


def score(raw):
    guard()
    kinds=("tick_weighted","equal_weight_control")
    states={stage:{k:mtf.Variant() for k in kinds} for stage in segments.STAGES}
    counts={stage:dict(bars=0,segments=0,anchorReady=0) for stage in states}
    for batch in segments.sessions(raw):
        if batch[0]["openTime"]>=segments.STAGES["validation"][1]:
            raise ValueError("holdout row reached scorer")
        for stage,(start,stop) in segments.STAGES.items():
            if batch[-1]["openTime"]<start or batch[0]["openTime"]>=stop:
                continue
            selected=[r for r in batch if r["openTime"]<stop]
            rows=lab.normalize(selected)
            left=next(i for i,r in enumerate(rows) if r["openTime"]>=start)
            counts[stage]["bars"]+=len(rows)-left
            counts[stage]["segments"]+=1
            f=lab.features(rows)
            m30=mtf.frames(rows,30)
            m60=mtf.frames(rows,60)
            a=anchors(selected)
            group=states[stage]
            for state in group.values():
                state.gap(rows[left])
            for i in range(left,len(rows)):
                if a[i] is not None:
                    counts[stage]["anchorReady"]+=1
                for k in kinds:
                    d=signal(i,rows,f,a,k)
                    group[k].step(rows[i],d,m30[i],m60[i],True)
    return dict(version=VERSION,counts=counts,
                results={stage:{k:v.report() for k,v in group.items()}
                         for stage,group in states.items()},
                assumptions=dict(anchor="UTC-day quote-count-weighted typical bid versus equal weight",
                                 initialRiskFraction=mtf.RISK,maxNotionalFraction=1.,
                                 maxHoldMinutes=mtf.HOLD,entryHoursUTC=[mtf.ENTRY_START,mtf.ENTRY_END],
                                 maxEntriesPerUTCDay=mtf.MAX_TRADES_PER_DAY,
                                 costBpsPerSide=list(mtf.COSTS)),
                trueVWAPValidated=False,realVolumeAvailable=False,
                validationReused=True,holdoutScored=False,productionApproved=False,
                fullHistoryAccepted=False,productNetValidated=False,automaticOrder=False,
                liveRuleChanged=False)


def main():
    guard()
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("archive")
    a=p.parse_args()
    inventory=GapInventory()
    with open(a.archive,"rb") as stream:
        report=score(source_prefix(stream,inventory))
    print(json.dumps(dict(status="tick_anchor_and_gap_inventory_only",
                          attribution="Sepaul Research, CC BY 4.0",sourceSha256=source.SHA256,
                          upstreamCommit=source.UPSTREAM,gapInventory=inventory.report(),report=report),
                     sort_keys=True,allow_nan=False))


if __name__=="__main__":
    main()
