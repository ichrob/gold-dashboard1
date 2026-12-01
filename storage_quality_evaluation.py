"""Bounded, resumable quality-metric evaluation without original deletion.

The metric source's 30-day retention and cold-metric reader are unchanged.
This saved overview does NOT replace the original, replayable metric evidence,
prove that individual formulas passed, or authorize source compaction.
"""
from collections import defaultdict
from datetime import datetime, timezone, timedelta
import hashlib
import json
import os
import threading
import time

_PAGE = 256
_THREAD = None
_THREAD_LOCK = threading.Lock()
_FAMILIES = frozenset(("display", "dmi", "product", "trade", "other"))
_STATES = frozenset(("matched", "mismatch", "unavailable", "observed",
                     "individual-metrics-no-overall-status",
                     "archived-original-not-inline", "unclassified"))
_SQL = """SELECT version,scope,bar_at,checked_at,
    CASE
      WHEN payload ? '_bobColdMetricV1' OR payload ? '_bobColdMetricV2'
        THEN 'archived-original-not-inline'
      WHEN jsonb_typeof(payload->'metrics')='object'
        AND NOT (payload ? 'status')
        THEN 'individual-metrics-no-overall-status'
      ELSE coalesce(payload->>'status','unclassified') END
    FROM bob_metric_checks
    WHERE (checked_at,version,scope,bar_at) >
          (%s::bigint,%s::text,%s::text,%s::bigint)
      AND checked_at<%s::bigint
    ORDER BY checked_at,version,scope,bar_at LIMIT %s"""


def family(scope):
    if type(scope) is not str or not scope:
        raise ValueError("Unusable quality scope")
    return next((x for x in ("display","dmi","product","trade")
                 if scope.startswith(x+":")), "other")


def validate(row, now_ms):
    """Return only safe labels and a digest of original source identity."""
    if type(row) not in (list,tuple) or len(row)!=5:
        raise ValueError("Bad metric evaluation row")
    version,scope,bar_at,checked_at,state=row
    if (type(version) is not str or not 1<=len(version)<=128 or
            type(scope) is not str or not 1<=len(scope)<=256 or
            type(bar_at) is not int or type(checked_at) is not int or
            not 0<=checked_at<=now_ms or
            not -(2**63)<=bar_at<2**63):
        raise ValueError("Unverifiable metric source")
    label = state if type(state) is str and state in _STATES else "unclassified"
    day=datetime.fromtimestamp(checked_at/1000,timezone.utc).date().isoformat()
    digest=hashlib.sha256(json.dumps(
        [version,scope,bar_at,checked_at,label],
        ensure_ascii=True,separators=(",",":")).encode("utf8")).digest()
    return day,family(scope),label,digest


def fold(rows, now_ms):
    if type(rows) is not list or len(rows)>_PAGE:
        raise ValueError("Unbounded quality evaluation page")
    groups=defaultdict(lambda:{"counts":defaultdict(int),"digests":[]})
    previous=None
    for row in rows:
        day,source,label,digest=validate(row,now_ms)
        key=(row[3],row[0],row[1],row[2])
        if previous is not None and key<=previous:
            raise ValueError("Unsorted or duplicate quality source")
        previous=key
        groups[(day,source)]["counts"][label]+=1
        groups[(day,source)]["digests"].append(digest)
    return groups


def init(conn):
    conn.execute("""CREATE TABLE IF NOT EXISTS bob_quality_eval_daily (
        day TEXT NOT NULL, family TEXT NOT NULL,
        records INTEGER NOT NULL DEFAULT 0,
        counts JSONB NOT NULL,
        receipt_chain_sha256 TEXT NOT NULL,
        updated_at TIMESTAMPTZ NOT NULL DEFAULT now(),
        PRIMARY KEY(day,family))""")
    conn.execute("""CREATE TABLE IF NOT EXISTS bob_quality_eval_cursor (
        singleton INTEGER PRIMARY KEY CHECK(singleton=1),
        checked_at BIGINT NOT NULL,version TEXT NOT NULL,
        scope TEXT NOT NULL,bar_at BIGINT NOT NULL,
        processed BIGINT NOT NULL DEFAULT 0,
        updated_at TIMESTAMPTZ NOT NULL DEFAULT now())""")
    __import__("storage_quality_history_replay").init(conn)


def capture(conn, now=None):
    now = datetime.now(timezone.utc) if now is None else now
    if not isinstance(now,datetime) or now.tzinfo is None:
        raise ValueError("Timezone-aware clock required")
    now_ms=int(now.timestamp()*1000)
    cutoff=now_ms-5*60*1000
    with conn.transaction():
        conn.execute("SET LOCAL statement_timeout='2500ms'")
        conn.execute("SET LOCAL lock_timeout='300ms'")
        locked=conn.execute("SELECT pg_try_advisory_xact_lock(hashtext(%s))",
                            ("bob-quality-eval-v1",)).fetchone()
        if locked!=(True,):
            return {"status":"busy","deletionAuthorized":False}
        cursor=conn.execute("""SELECT checked_at,version,scope,bar_at,processed
            FROM bob_quality_eval_cursor WHERE singleton=1 FOR UPDATE""").fetchone()
        lower=cursor if cursor else (0,"","",-(2**63),0)
        rows=conn.execute(_SQL,(*lower[:4],cutoff,_PAGE)).fetchall()
        groups=fold(rows,now_ms)
        for (day,group),detail in groups.items():
            old=conn.execute("""SELECT records,counts,receipt_chain_sha256
                FROM bob_quality_eval_daily WHERE day=%s AND family=%s
                FOR UPDATE""",(day,group)).fetchone()
            total,counted,chain=(old if old else (0,{},"0"*64))
            if type(total) is not int or type(counted) is not dict or (
                    type(chain) is not str or len(chain)!=64):
                raise ValueError("Invalid stored evaluation")
            counts={k:v for k,v in counted.items()
                    if k in _STATES and type(v) is int and v>=0}
            for label,n in detail["counts"].items():
                counts[label]=counts.get(label,0)+n
            chain_hash=hashlib.sha256(bytes.fromhex(chain))
            for digest in detail["digests"]:
                chain_hash.update(digest)
            conn.execute("""INSERT INTO bob_quality_eval_daily
                (day,family,records,counts,receipt_chain_sha256)
                VALUES(%s,%s,%s,%s::jsonb,%s)
                ON CONFLICT(day,family) DO UPDATE SET
                  records=excluded.records,counts=excluded.counts,
                  receipt_chain_sha256=excluded.receipt_chain_sha256,
                  updated_at=now()""",
                (day,group,total+len(detail["digests"]),
                 json.dumps(counts,sort_keys=True),chain_hash.hexdigest()))
        if rows:
            last=rows[-1]
            conn.execute("""INSERT INTO bob_quality_eval_cursor
                (singleton,checked_at,version,scope,bar_at,processed)
                VALUES(1,%s,%s,%s,%s,%s)
                ON CONFLICT(singleton) DO UPDATE SET
                  checked_at=excluded.checked_at,version=excluded.version,
                  scope=excluded.scope,bar_at=excluded.bar_at,
                  processed=excluded.processed,updated_at=now()""",
                (last[3],last[0],last[1],last[2],lower[4]+len(rows)))
    return {"status":"page-recorded" if rows else "caught-up-as-observed",
            "processed":len(rows),"fullHistoryVerified":False,
            "metricPassVerified":False,"sourceRowsModified":False,
            "deletionAuthorized":False,"physicalBytesFreed":None}


def summarize_daily_labels(rows, start_day, end_day):
    """Summarize existing UTC daily aggregates, never individual formula proof."""
    if not isinstance(rows, list) or len(rows) > 35:
        raise ValueError("Unbounded daily quality summary")
    start = datetime.strptime(start_day, "%Y-%m-%d").date()
    end = datetime.strptime(end_day, "%Y-%m-%d").date()
    if (end - start).days != 7:
        raise ValueError("Expected seven completed UTC days")
    groups = {}
    seen = set()
    for day, group, n, counts in rows:
        if (type(day) is not str or not start_day <= day < end_day
                or datetime.strptime(day, "%Y-%m-%d").date().isoformat() != day
                or group not in _FAMILIES or (day, group) in seen
                or type(n) is not int or not 0 <= n <= 10**12
                or type(counts) is not dict
                or any(k not in _STATES or type(v) is not int or not 0 <= v <= 10**12
                       for k, v in counts.items())
                or sum(counts.values()) != n):
            raise ValueError("Invalid stored daily quality aggregate")
        seen.add((day, group))
        item = groups.setdefault(group, {"records": 0, "observedDays": 0,
                                         "counts": {k: 0 for k in sorted(_STATES)}})
        item["records"] += n
        item["observedDays"] += 1
        for label, count in counts.items():
            item["counts"][label] += count
    return {"status": "observed" if rows else "not-observed",
            "startDay": start_day, "endDayExclusive": end_day,
            "families": groups, "scope": "stored-labels-not-independent-recalculation",
            "fullHistoryVerified": False, "metricPassVerified": False,
            "deletionAuthorized": False}


def daily_label_report(conn, now=None):
    """Read only the tiny existing aggregate table, never original payloads."""
    now = datetime.now(timezone.utc) if now is None else now
    if not isinstance(now, datetime) or now.tzinfo is None:
        return {"status": "not-observed"}
    end = now.astimezone(timezone.utc).date()
    start = end - timedelta(days=7)
    import external_history_result
    if external_history_result.enabled():
        saved = project_daily_labels(external_history_result.current().get('quality'))
        if saved.get('endDayExclusive') == end.isoformat():
            return saved
        return {'status':'not-observed'}
    try:
        # Discard SELECT-local settings even inside a caller-owned transaction.
        with conn.transaction(force_rollback=True):
            conn.execute("SET LOCAL statement_timeout='500ms'")
            conn.execute("SET LOCAL lock_timeout='200ms'")
            rows = conn.execute("""SELECT day,family,records,counts
                FROM bob_quality_eval_daily
                WHERE day >= %s AND day < %s ORDER BY day,family LIMIT 36""",
                (start.isoformat(), end.isoformat())).fetchall()
        return summarize_daily_labels(rows, start.isoformat(), end.isoformat())
    except Exception:
        return {"status": "not-observed"}


def project_daily_labels(value):
    """Validate compact, fixed-label counts before private diagnostics exposure."""
    if not isinstance(value, dict) or value.get("status") != "observed":
        return {"status": "not-observed"}
    try:
        start, end = value["startDay"], value["endDayExclusive"]
        if (datetime.strptime(end, "%Y-%m-%d") -
                datetime.strptime(start, "%Y-%m-%d")).days != 7:
            return {"status": "not-observed"}
        if any(datetime.strptime(day, "%Y-%m-%d").date().isoformat() != day
               for day in (start, end)):
            return {"status": "not-observed"}
        groups = value["families"]
        if type(groups) is not dict or not groups or not set(groups) <= _FAMILIES:
            return {"status": "not-observed"}
        clean = {}
        for group, item in groups.items():
            n, days, counts = item["records"], item["observedDays"], item["counts"]
            if (type(n) is not int or not 0 <= n <= 10**13
                    or type(days) is not int or not 1 <= days <= 7
                    or type(counts) is not dict or set(counts) != _STATES
                    or any(type(v) is not int or not 0 <= v <= 10**13
                           for v in counts.values())
                    or sum(counts.values()) != n):
                return {"status": "not-observed"}
            clean[group] = {"records": n, "observedDays": days,
                            "counts": {k: counts[k] for k in sorted(_STATES)}}
        return {"status": "observed", "startDay": start, "endDayExclusive": end,
                "families": clean, "scope": "stored-labels-not-independent-recalculation",
                "fullHistoryVerified": False, "metricPassVerified": False,
                "deletionAuthorized": False}
    except (KeyError, TypeError, ValueError, OverflowError):
        return {"status": "not-observed"}


def report(conn):
    try:
        # Discard SELECT-local settings even inside a caller-owned transaction.
        with conn.transaction(force_rollback=True):
            conn.execute("SET LOCAL statement_timeout='500ms'")
            row=conn.execute("SELECT processed FROM bob_quality_eval_cursor "
                             "WHERE singleton=1").fetchone()
        n=row[0] if row and type(row[0]) is int and 0<=row[0]<=10**12 else None
        return {"status":"observed" if n is not None else "warming",
                "processedRecords":n,"sourceCoverage":"forward-only-not-replayed",
                "dailyLabels":daily_label_report(conn),
                "historicalReview":__import__("storage_quality_history_replay").report(conn),
                "metricPassVerified":False,"fullHistoryVerified":False,
                "deletionAuthorized":False,"physicalBytesFreed":None}
    except Exception:
        return {"status":"not-observed","deletionAuthorized":False,
                "physicalBytesFreed":None}


@__import__("ocr_workload_priority").maintenance
def run_once(factory=None):
    if factory is None:
        factory=__import__("cold_metrics").connect
    with factory() as conn:
        if not conn.autocommit:
            raise ValueError("Dedicated autocommit connection required")
        result = capture(conn)
        # Use the same worker and connection; a deferred optional page
        # never changes the successful regular evaluation result.
        try:
            history = __import__("storage_quality_history_replay").maybe_capture(conn)
            result["historicalReviewStatus"] = history["status"]
        except Exception:
            result["historicalReviewStatus"] = "deferred"
        return result


def start():
    global _THREAD
    if not os.environ.get("DATABASE_URL") or os.environ.get(
            "BOB_QUALITY_EVAL_DISABLED")=="1":
        return
    with _THREAD_LOCK:
        if _THREAD is not None:
            return
        from closed_market_policy import historical_ticks

        def loop():
            for _ in historical_ticks(270):
                try:
                    if __import__("archive_worker").status().get("status")=="running":
                        outcome={"status":"archive-running"}
                    else:
                        outcome=run_once()
                except Exception:
                    outcome={"status":"deferred"}
                print("BOB_QUALITY_EVALUATION "+json.dumps({
                    "status":outcome["status"],"historicalReviewStatus":outcome.get("historicalReviewStatus"),"sourceRowsModified":False,
                    "deletionAuthorized":False},sort_keys=True),flush=True)
        _THREAD=threading.Thread(target=loop,name="bob-quality-evaluation",
                                 daemon=True)
        _THREAD.start()
