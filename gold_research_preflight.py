"""Operational readiness for the research lab, never a trading permission.

Uses existing cgroup telemetry and source-isolated original archive. The probe
writes no database rows, opens no new source feeds, and returns no price data.
A positive sample is not a sustained production load proof.
"""
import math
import time
from collections import Counter
from datetime import datetime, timezone
from zoneinfo import ZoneInfo

import gold_research_archive as archive
import gold_research_center as center
import memory_watch

ZONE=ZoneInfo("Europe/Zurich")
MIN_HEADROOM_MIB=160
MAX_FRACTION=.65
MAX_READ_SECONDS=5
MAX_CALC_SECONDS=30


def headroom(sample=None):
    sample=memory_watch.snapshot() if sample is None else sample
    used,limit=sample.get("containerMiB"),sample.get("limitMiB")
    valid=all(type(v) in (int,float) and math.isfinite(v) for v in (used,limit))
    ok=valid and 0<=used<limit and limit-used>=MIN_HEADROOM_MIB and used<=MAX_FRACTION*limit
    return dict(allowed=bool(ok),usedMiB=used if valid else None,
                limitMiB=limit if valid else None,
                reason="observed_headroom" if ok else "insufficient_or_unknown_headroom")


def coverage(raw):
    rows=center.lab.normalize(raw)
    by_day=Counter()
    clocks=set()
    longest=run=0
    previous=None
    for b in rows:
        t=b["openTime"]
        run=run+1 if previous is not None and t-previous==60000 else 1
        longest=max(longest,run)
        previous=t
        local=datetime.fromtimestamp(t/1000,ZONE)
        if local.weekday()<5 and 8<=local.hour<19:
            by_day[local.date().isoformat()]+=1
            clocks.add(t)
    return dict(bars=len(rows),longestContiguousBars=longest,
                observedWeekdays=len(by_day),completeSessions=sum(v==660 for v in by_day.values()),
                firstAt=rows[0]["openTime"] if rows else None,
                lastAt=rows[-1]["openTime"] if rows else None,
                enoughForInitialMatrix=len(rows)>=2400,
                enoughForTwentyDayReview=sum(v==660 for v in by_day.values())>=20,
                note="Coverage of bounded archive; not historical publication or market uptime proof.")


def probe(db, *, now=None, calculate=False):
    now=now or datetime.now(timezone.utc)
    base=dict(readOnly=True,automaticOrder=False,liveRuleChanged=False,
              productNetValidated=False,observedAt=now.isoformat(),
              mode="RESEARCH_ONLY",buildVersion=center.VERSION)
    before=headroom()
    if not before["allowed"]:
        return dict(base,status="deferred_memory",before=before)
    started=time.monotonic()
    with db() as conn:
        raw,provenance=archive.read_rows(conn,as_of=now)
    read_seconds=time.monotonic()-started
    after_read=headroom()
    evidence=coverage(raw)
    report=dict(base,status="coverage_only",before=before,afterRead=after_read,
                readSeconds=round(read_seconds,3),coverage=evidence,
                source=provenance["sourceKey"],ambiguousClocks=provenance["ambiguousClocks"],
                historicalAvailabilityVerified=False,calculationPerformed=False)
    if not calculate:
        return report
    if not after_read["allowed"] or read_seconds>MAX_READ_SECONDS:
        return dict(report,status="deferred_resource")
    if not evidence["enoughForInitialMatrix"]:
        return dict(report,status="insufficient_archive")
    started=time.monotonic()
    result=center.run(raw)
    elapsed=time.monotonic()-started
    after=headroom()
    return dict(report,status="sample_completed" if elapsed<=MAX_CALC_SECONDS and after["allowed"]
                else "sample_resource_warning",calculationPerformed=True,
                calculationSeconds=round(elapsed,3),afterCalculation=after,
                reportBytes=len(center.canonical(result)),reportStatus=result["status"],
                sustainedHeadroomVerified=False,activationApproved=False)
