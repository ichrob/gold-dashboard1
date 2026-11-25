"""Explicit offline reader for existing Bob candle evidence, no writes.

Use a dedicated idle psycopg connection; never run in a live analysis transaction.
Recorded-at cutoff bounds archive vintage, not historical market availability.
No arbitrary selection among conflicting revisions; ambiguous clocks are omitted.
"""
import math
from collections import Counter
from datetime import datetime, timezone

import gold_research_center as center

MAX_RECORDS = 8400
SOURCE = "biquote/1m"  # Fixed broker-reference source; never splice providers.


def read_rows(conn, *, as_of, limit=MAX_RECORDS):
    if (not isinstance(as_of,datetime) or as_of.tzinfo is None
            or type(limit) is not int or not 1<=limit<=MAX_RECORDS):
        raise ValueError("bounded aware archive cutoff required")
    if as_of>datetime.now(timezone.utc):
        raise ValueError("future archive cutoff")
    from psycopg.pq import TransactionStatus
    if conn.info.transaction_status!=TransactionStatus.IDLE:
        raise ValueError("dedicated idle read connection required")
    cutoff_ms=int(as_of.timestamp()*1000)
    with conn.transaction():
        conn.execute("SET TRANSACTION READ ONLY")
        conn.execute("SET LOCAL statement_timeout = '1500ms'")
        conn.execute("SET LOCAL lock_timeout = '200ms'")
        records=conn.execute("""SELECT open_time,payload FROM bob_candle_evidence
            WHERE source_key=%s AND open_time<=%s AND recorded_at<=%s
            ORDER BY open_time DESC,fingerprint DESC LIMIT %s""",
            (SOURCE,cutoff_ms-60000,as_of,limit+1)).fetchall()
    if len(records)>limit+1:
        raise ValueError("archive reader exceeded bound")
    clipped=len(records)>limit
    if clipped:
        # Remove the entire boundary clock, whose revisions may be incomplete.
        boundary=records[-1][0]
        records=[r for r in records[:limit] if r[0]!=boundary]
    counts=Counter(t for t,_ in records)
    ambiguous=sum(n>1 for n in counts.values())
    raw=[]
    for clock,bar in reversed(records):
        if counts[clock]!=1:
            continue
        if (type(clock) is not int or not isinstance(bar,dict)
                or bar.get("openTime")!=clock):
            raise ValueError("archive clock mismatch")
        raw.append(dict(bar,openTime=clock))
    import candle_reliability as archive
    checked=[]
    # Existing provenance validator is intentionally capped at 2,000 rows.
    for i in range(0,len(raw),2000):
        checked.extend(archive.validated(SOURCE,raw[i:i+2000],now=as_of.timestamp()))
    checked=[dict(b,openTime=int(b["openTime"])) for b in checked]
    center.lab.normalize(checked)
    return checked,dict(sourceKey=SOURCE,archiveAsOf=as_of.isoformat(),
                        rowLimit=limit,clipped=clipped,ambiguousClocks=ambiguous,
                        historicalAvailabilityVerified=False,referenceKind="broker_XAU_USD_not_verified_spot")


def report(conn, *, as_of, limit=MAX_RECORDS):
    rows,provenance=read_rows(conn,as_of=as_of,limit=limit)
    result=center.run(rows)
    result["archiveEvidence"]=provenance
    if len(center.canonical(result))>center.MAX_REPORT_BYTES:
        raise ValueError("archive report exceeds bound")
    return result
