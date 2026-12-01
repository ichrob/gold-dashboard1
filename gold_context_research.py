"""Offline context research. No live feed, orders or policy changes.

All input observations must be original and available at their recorded
publication time. Revised values need distinct vintages; this prototype
rejects late/out-of-order observations instead of reconstructing vintages.
"""
import bisect
import math
import statistics
from collections import defaultdict

import gold_intraday_research as lab

VERSION = "gold-context-v1"
ASSETS = ("DXY", "US10Y", "US10Y_REAL", "XAG/USD")
MAX_AGE = {"DXY":15*60000,"US10Y":60*60000,
           "US10Y_REAL":24*60*60000,"XAG/USD":15*60000}
EVENT_TYPES = ("CPI","NFP","FOMC","PCE","GDP")


def _finite(x):
    return type(x) in (int,float) and math.isfinite(x)


def _time(x):
    return type(x) is int and x>=0


def prepare_context(series, events):
    if not isinstance(series,dict) or set(series)-set(ASSETS):
        raise ValueError("unknown context series")
    prepared={}
    for name in ASSETS:
        raw=series.get(name,[])
        if not isinstance(raw,list) or len(raw)>lab.MAX_BARS:
            raise ValueError("bounded context required")
        times,values=[],[]
        last_observed=-1
        source=None
        for row in raw:
            if not isinstance(row,dict):
                raise ValueError("invalid context")
            obs,avail,val=row.get("observedAt"),row.get("availableAt"),row.get("value")
            if (not _time(obs) or not _time(avail) or avail<obs or obs<=last_observed
                    or (times and avail<=times[-1]) or not _finite(val)
                    or (name in ("DXY","XAG/USD") and val<=0)
                    or row.get("observed") is not True or row.get("estimated") is True
                    or row.get("revised") is not False or not row.get("source")
                    or row.get("asset")!=name):
                raise ValueError("invalid point-in-time context observation")
            if source is None:
                source=row["source"]
            if row["source"]!=source:
                raise ValueError("mixed context source")
            times.append(avail)
            values.append((obs,val))
            last_observed=obs
        prepared[name]=(times,values)
    if not isinstance(events,list) or len(events)>2000:
        raise ValueError("bounded event input required")
    seen=set()
    out=[]
    for e in events:
        if not isinstance(e,dict):
            raise ValueError("invalid event")
        release,known=e.get("releaseAt"),e.get("availableAt")
        if (not _time(release) or not _time(known) or known<release
                or e.get("kind") not in EVENT_TYPES or not e.get("id")
                or e["id"] in seen or not e.get("source")
                or e.get("observed") is not True or e.get("revised") is not False):
            raise ValueError("invalid original release")
        seen.add(e["id"])
        out.append((known,release,e["kind"]))
    return prepared,sorted(out)


def at_time(prepared, events, now):
    """Use only inputs published no later than the closed-bar signal time."""
    signals={}
    for name,(times,values) in prepared.items():
        i=bisect.bisect_right(times,now)-1
        if i<1:
            signals[name]=None
            continue
        obs,v=values[i]
        prev,p=values[i-1]
        if now-obs>MAX_AGE[name] or obs-prev>2*MAX_AGE[name]:
            signals[name]=None
        else:
            signals[name]=1 if v>p else -1 if v<p else 0
    # This is only post-release evidence; no implied calendar completeness.
    recent=sorted({kind for known,release,kind in events
                   if known<=now and 0<=now-release<=30*60000})
    return signals,recent


def study(raw, series, events, *, strategy="momentum", hold=60):
    if strategy not in ("momentum","trend","breakout") or hold not in lab.HOLDS:
        raise ValueError("predeclared strategy/horizon required")
    rows=lab.normalize(raw)
    f=lab.features(rows)
    prepared,releases=prepare_context(series,events)
    buckets=defaultdict(list)
    coverage=defaultdict(int)
    count=unknown=0
    i=max(lab.WARMUP,len(rows)*2//3)
    while i+hold<len(rows):
        d=lab.signal(strategy,i,rows,f)
        if not d:
            i+=1
            continue
        count+=1
        ctx,recent=at_time(prepared,releases,rows[i]["openTime"]+lab.MINUTE)
        keys=[]
        for name,val in ctx.items():
            if val is None:
                label="unknown"
            elif val==0:
                label="flat"
            else:
                expected=val if name=="XAG/USD" else -val
                label="aligned" if expected==d else "opposed"
            keys.append(name+":"+label)
        keys.extend("post_release:"+k for k in recent)
        # No-event evidence is not proof of no macro news.
        if not recent:
            keys.append("release_not_observed")
        for key in keys:
            coverage[key]+=1
        t=lab.outcome(rows,f,i,d,hold,"fixed_time")
        if t is None:
            unknown+=1
        else:
            for key in keys:
                buckets[key].append(t["net"])
        i+=hold+1
    return dict(version=VERSION,status="descriptive_only" if count-unknown>=30
                else "insufficient_evidence",candidates=count,unknownOutcomes=unknown,
                cohorts={k:dict(opportunities=n,known=len(buckets[k]),
                               meanNetPct=100*statistics.mean(buckets[k]) if buckets[k] else None,
                               wins=sum(v>0 for v in buckets[k]))
                         for k,n in sorted(coverage.items())},
                note="Point-in-time descriptive cohorts; no causal or predictive proof, no event calendar coverage assumption.",
                productNetValidated=False,automaticOrder=False,liveRuleChanged=False)
