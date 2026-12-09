"""External chronological development/validation cost sensitivity study.

Reuses the checked immutable Sepaul CFD bid archive, never estimates broker
fills. No holdout returns, database, network, order, scheduler or Render use.
"""
import argparse
import csv
import json
import math
import os
import zipfile
from bisect import bisect_left
from datetime import datetime, timezone
from pathlib import PurePosixPath

import bob_sepaul_development_pilot as source
import bob_long_history_segments as segments
import bob_long_history_strategies as extras
import gold_intraday_research as lab
from bob_long_history_audit import digest

VERSION = "bob-research-cost-v1"
COSTS = (0, 1, 2, 4, 8, 24)
HOLD = 60
STAGES = segments.STAGES


def external_only():
    if any(k in os.environ for k in ("RENDER","RENDER_SERVICE_ID","RENDER_EXTERNAL_URL")):
        raise ValueError("external executor required")


class Stats:
    """Log-equity accumulation; no loss of precision from compounded underflow."""
    def __init__(self):
        self.n = self.pos = 0
        self.gross = self.net = self.wins = self.losses = 0.
        self.logequity = self.peak = self.dd = 0.

    def add(self, gross, cost):
        net = gross - 2*cost/10000
        if not math.isfinite(net) or net <= -1:
            raise ValueError("invalid normalized return")
        self.n += 1
        self.pos += net > 0
        self.gross += gross
        self.net += net
        self.wins += max(net,0)
        self.losses += max(-net,0)
        self.logequity += math.log1p(net)
        self.peak = max(self.peak,self.logequity)
        self.dd = max(self.dd,-math.expm1(self.logequity-self.peak))

    def report(self):
        return dict(trades=self.n, netPct=100*math.expm1(self.logequity),
                    logEquity=self.logequity, closedDrawdownPct=100*self.dd,
                    expectancyBps=10000*self.net/self.n if self.n else None,
                    grossBreakEvenBpsPerSide=5000*self.gross/self.n if self.n else None,
                    hitRate=self.pos/self.n if self.n else None,
                    profitFactor=self.wins/self.losses if self.losses else None)


def evidence(rows,f,start,end,name,confirm):
    """Same entry/exit as v2, with one replay per strategy for all cost assumptions."""
    i=max(start,lab.WARMUP)
    while i+HOLD<end:
        d=(extras.signal(name,i,rows,f) if name in extras.EXTRA
           else lab.signal(name,i,rows,f,confirm))
        if d:
            t=lab.outcome(rows,f,i,d,HOLD,"fixed_time",0,8)
            if t is not None:
                yield t
                i=t["end"]+1
                continue
        i+=1


def score(raw):
    external_only()
    results = {stage:{} for stage in STAGES}
    annual = {stage:{} for stage in STAGES}
    counts = {stage:dict(bars=0,segments=0,shortSegments=0) for stage in STAGES}
    for batch in segments.sessions(raw):
        if batch[0]["openTime"] >= STAGES["validation"][1]:
            break
        if batch[-1]["openTime"] < STAGES["development"][0]:
            continue
        for stage,(start,stop) in STAGES.items():
            if batch[-1]["openTime"]<start or batch[0]["openTime"]>=stop:
                continue
            rows=lab.normalize([r for r in batch if r["openTime"]<stop])
            left=bisect_left([r["openTime"] for r in rows],start)
            n=len(rows)
            counts[stage]["bars"]+=n-left
            counts[stage]["segments"]+=1
            if max(left,lab.WARMUP)+HOLD>=n:
                counts[stage]["shortSegments"]+=1
                continue
            f=lab.features(rows)
            for label,name,confirm in segments.VARIANTS:
                if name=="no_trade":
                    continue
                for t in evidence(rows,f,left,n,name,confirm):
                    if not start<=t["signalAt"]<=rows[t["end"]]["openTime"]<stop:
                        raise ValueError("cohort crossed")
                    year=str(datetime.fromtimestamp(t["signalAt"]/1000,timezone.utc).year)
                    for cost in COSTS:
                        key=f"{label}:{cost}"
                        results[stage].setdefault(key,Stats()).add(t["gross"],cost)
                        annual[stage].setdefault(year,{}).setdefault(key,Stats()).add(t["gross"],cost)
    keys=[f"{label}:{cost}" for label,_,_ in segments.VARIANTS for cost in COSTS]
    return dict(version=VERSION,counts=counts,costBpsPerSide=list(COSTS),
                maxHoldMinutes=HOLD,metricKind="normalized CFD bid proxy; assumed costs, no leverage or risk sizing",
                results={stage:{k:values.get(k,Stats()).report() for k in keys}
                         for stage,values in results.items()},
                annual={stage:{year:{k:values.get(k,Stats()).report() for k in keys}
                               for year,values in byyear.items()} for stage,byyear in annual.items()},
                blocked=list(segments.BLOCKED),holdoutScored=False,
                strategySelected=False,productNetValidated=False,fullHistoryAccepted=False,
                liveRuleChanged=False,automaticOrder=False)


def verified_prefix(stream):
    """Second read of already hash-checked ZIP; never yield held-out candles."""
    stop=STAGES["validation"][1]
    with zipfile.ZipFile(stream) as archive:
        matches=[x for x in archive.infolist() if PurePosixPath(x.filename).name=="xauusd_m1.csv"]
        if len(matches)!=1:
            raise ValueError("ambiguous M1 source")
        with archive.open(matches[0]) as f:
            if next(csv.reader([f.readline(513).decode("utf-8-sig").strip()]))!=source.HEADER:
                raise ValueError("source schema changed")
            while True:
                line=f.readline(513)
                if not line:
                    break
                if len(line)>512:
                    raise ValueError("oversized row")
                cols=next(csv.reader([line.decode("ascii").strip()]))
                t=int(datetime.fromisoformat(cols[0]).replace(tzinfo=timezone.utc).timestamp())*1000
                if t>=stop:
                    break
                o,h,l,c=map(float,cols[1:5])
                yield dict(instrument="XAU/USD",source=source.SOURCE,openTime=t,
                           open=o,high=h,low=l,close=c,isOpen=False,estimated=False)


def main():
    external_only()
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("archive")
    a=p.parse_args()
    with open(a.archive,"rb") as stream:
        _,proof=source.inspect(stream,source.SHA256,source.ARCHIVE_BYTES,source.ROW_COUNT,
                               source.FIRST,source.LAST)
        report=score(verified_prefix(stream))
        if digest(stream)!=source.SHA256:
            raise ValueError("archive changed during study")
    # Persist summaries only in this one-time job log, not raw data or trade rows.
    print(json.dumps(dict(status="development_validation_cfd_proxy_only",
                          sourceProof=proof,attribution="Sepaul Research, CC BY 4.0",
                          upstreamCommit=source.UPSTREAM,report=report),
                     sort_keys=True,allow_nan=False))


if __name__=="__main__":
    main()
