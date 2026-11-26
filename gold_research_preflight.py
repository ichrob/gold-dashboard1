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
MAX_CLOCK_RECORDS=3000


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
    return clock_coverage([b["openTime"] for b in rows], prices_validated=True)


def clock_coverage(times, *, prices_validated=False):
    if (not isinstance(times,list) or any(type(t) is not int or t<0 or t%60000 for t in times)
            or any(a>=b for a,b in zip(times,times[1:]))):
        raise ValueError("ordered unique minute clocks required")
    by_day=Counter()
    longest=run=0
    previous=None
    for t in times:
        run=run+1 if previous is not None and t-previous==60000 else 1
        longest=max(longest,run)
        previous=t
        local=datetime.fromtimestamp(t/1000,ZONE)
        if local.weekday()<5 and 8<=local.hour<19:
            by_day[local.date().isoformat()]+=1
    complete=sum(v==660 for v in by_day.values())
    return dict(bars=len(times),longestContiguousBars=longest,
                observedWeekdays=len(by_day),completeSessions=complete,
                firstAt=times[0] if times else None,lastAt=times[-1] if times else None,
                enoughForInitialMatrix=len(times)>=2400 if prices_validated else None,
                clockCountMeetsInitialMinimum=len(times)>=2400,
                enoughForTwentyDayReview=complete>=20 if prices_validated else None,
                pricesValidated=prices_validated,
                note="Clock coverage alone does not verify original OHLC, historical publication or research readiness.")


def read_clocks(conn, *, as_of):
    """Bound the index prefix before testing recorded_at; no price JSON read."""
    from psycopg.pq import TransactionStatus
    if (as_of.tzinfo is None or as_of>datetime.now(timezone.utc)
            or conn.info.transaction_status!=TransactionStatus.IDLE):
        raise ValueError("idle connection and valid cutoff required")
    with conn.transaction():
        conn.execute("SET TRANSACTION READ ONLY")
        conn.execute("SET LOCAL statement_timeout = '500ms'")
        conn.execute("SET LOCAL lock_timeout = '100ms'")
        records=conn.execute("""SELECT open_time,recorded_at<=%s AS recorded_by_cutoff
            FROM (SELECT open_time,recorded_at,fingerprint
                FROM bob_candle_evidence WHERE source_key=%s AND open_time<=%s
                ORDER BY open_time DESC,fingerprint DESC LIMIT %s) bounded
            ORDER BY open_time DESC,fingerprint DESC""",
            (as_of,archive.SOURCE,int(as_of.timestamp()*1000)-60000,
             MAX_CLOCK_RECORDS+1)).fetchall()
    if len(records)>MAX_CLOCK_RECORDS+1:
        raise ValueError("probe exceeded row bound")
    clipped=len(records)>MAX_CLOCK_RECORDS
    if clipped:
        boundary=records[-1][0]
        records=[r for r in records[:MAX_CLOCK_RECORDS] if r[0]!=boundary]
    counts=Counter(t for t,_ in records)
    times=sorted(t for t,known in records if counts[t]==1 and known is True)
    return times,dict(sourceKey=archive.SOURCE,ambiguousClocks=sum(n>1 for n in counts.values()),
                      clipped=clipped,rowLimit=MAX_CLOCK_RECORDS,
                      omittedAfterCutoff=sum(known is not True for _,known in records))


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
        if calculate:
            raw,provenance=archive.read_rows(conn,as_of=now)
        else:
            times,provenance=read_clocks(conn,as_of=now)
    read_seconds=time.monotonic()-started
    after_read=headroom()
    evidence=coverage(raw) if calculate else clock_coverage(times)
    report=dict(base,status="coverage_only" if calculate else "clock_coverage_only",before=before,afterRead=after_read,
                readSeconds=round(read_seconds,3),coverage=evidence,
                source=provenance["sourceKey"],ambiguousClocks=provenance["ambiguousClocks"],
                historicalAvailabilityVerified=False,calculationPerformed=False,
                activationApproved=False,archiveRowLimit=provenance.get("rowLimit"),
                clipped=provenance.get("clipped"),omittedAfterCutoff=provenance.get("omittedAfterCutoff"))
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
