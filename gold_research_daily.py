"""One bounded daily research report on the existing push service.

No automatic live-rule change, broker access, retention or deletion. Disabled
unless explicitly enabled after checking production resource headroom.
"""
import json
import os
import threading
import time
from contextlib import contextmanager
from datetime import datetime, timezone
from zoneinfo import ZoneInfo

import gold_research_archive as archive
import gold_research_center as center
import gold_research_forward as forward
import gold_research_preflight as preflight
import gold_legacy_research_review as legacy

ZONE = ZoneInfo("Europe/Zurich")
FLAG = "BOB_INTRADAY_RESEARCH_ENABLED"
PROBE_FLAG = "BOB_INTRADAY_RESEARCH_PROBE_ENABLED"
_probe_day = None
_lock = threading.Lock()
_last_day = None
_retry_at = 0.


def enabled():
    return os.environ.get(FLAG,"")=="1"


def init(conn):
    conn.execute("""CREATE TABLE IF NOT EXISTS bob_intraday_research_daily (
        run_day DATE NOT NULL, version TEXT NOT NULL,
        calculated_at TIMESTAMPTZ NOT NULL DEFAULT now(),
        input_sha TEXT NOT NULL, status TEXT NOT NULL,
        report JSONB NOT NULL,
        PRIMARY KEY(run_day,version))""")


def read(conn):
    rows=conn.execute("""SELECT run_day,version,calculated_at,status,report
        FROM bob_intraday_research_daily ORDER BY run_day DESC,calculated_at DESC
        LIMIT 1""").fetchall()
    return dict(mode="RESEARCH_ONLY",enabled=enabled(),latestReport=(
        dict(day=rows[0][0].isoformat(),version=rows[0][1],
             calculatedAt=rows[0][2].isoformat(),status=rows[0][3],
             report=rows[0][4]) if rows else None),
        automaticOrder=False,liveRuleChanged=False)


def diagnostic_summary(conn):
    """One stored report only; no calculations, raw evidence or strategy approval."""
    import math
    base=dict(status="unavailable",readOnly=True,realOrders=False,
              productNetValidated=False,liveRuleChanged=False,
              scope="stored-intraday-report-not-hourly-walkforward")
    if not enabled():
        return dict(base,status="disabled")
    result=read(conn)
    row=result.get("latestReport")
    if row is None:
        return dict(base,status="not-yet-stored")
    report=row.get("report")
    if (not isinstance(report,dict) or row.get("version")!=center.VERSION
            or report.get("version")!=center.VERSION
            or row.get("status") not in ("descriptive_only","insufficient_data")
            or report.get("status")!=row["status"]):
        return dict(base,reason="stored-report-invalid-or-other-version")
    def numeric(obj, keys):
        if not isinstance(obj,dict):
            obj={}
        return {k:obj[k] if type(obj.get(k)) in (int,float)
                and math.isfinite(obj[k]) else None for k in keys}
    evidence=numeric(report.get("evidence"),("bars","firstAt","lastAt"))
    archive_evidence=report.get("archiveEvidence")
    archive_evidence=archive_evidence if isinstance(archive_evidence,dict) else {}
    operating=report.get("operatingSample")
    walk=report.get("walkForward")
    walk=walk if isinstance(walk,dict) else {}
    forward=report.get("forwardReview")
    forward=forward if isinstance(forward,dict) else {}
    paired=report.get("pairedStopResearch")
    paired=paired if isinstance(paired,dict) else {}
    paired_arms=paired.get("arms")
    paired_arms=paired_arms if isinstance(paired_arms,dict) else {}
    paired_summary=dict(status=paired.get("status") if paired.get("version")=="paired-structure-close-v1"
        and paired.get("status") in ("descriptive_only","insufficient_paired_cases") else "not-yet-stored",
        scope="historical-reference-close-proxy",liveBaselineReplicated=False,
        productNetValidated=False,costsIncluded=False,realOrders=False,
        **numeric(paired,("cases","skippedGaps","skippedPlans","horizonMinutes","caseCap")),
        arms={k:numeric(paired_arms.get(k),("cases","meanGrossReferenceMovePct","meanGivebackPct",
            "meanMaePct","meanMinutes","stops","targets"))
            for k in ("structure15m","structure5m","structure1m")})
    return dict(base,status="observed",day=row["day"],calculatedAt=row["calculatedAt"],
        version=center.VERSION,reportStatus=row["status"],evidence=evidence,
        requiredBars=report.get("requiredBars") if type(report.get("requiredBars")) is int else None,
        archive=dict(sourceKey="biquote/1m" if archive_evidence.get("sourceKey")=="biquote/1m" else None,
                     **numeric(archive_evidence,("rowLimit","ambiguousClocks"))),
        operatingSample=numeric(operating,("calculationSeconds",)),
        pairedStopResearch=paired_summary,
        walkForward={k:numeric(walk.get(k),("trades","netPct","maxDrawdownPct","hitRate","profitFactor"))
                     for k in ("selected","baseline","stress")},
        forwardReview=dict(status=forward.get("status") if forward.get("status") in (
            "awaiting_candidate","collecting","protocol_changed_review_required",
            "independent_review_candidate","no_forward_advantage","insufficient_forward_evidence") else None,
            **numeric(forward,("attempts","unknownSessions","skippedWeekdays"))))


def validate_report(result):
    if (not isinstance(result,dict) or result.get("version")!=center.VERSION
            or result.get("status") not in ("descriptive_only","insufficient_data")
            or any(result.get(k) is not False for k in
                   ("automaticOrder","liveRuleChanged","productNetValidated","storageWritten"))):
        raise ValueError("invalid research report")
    digest=(result.get("evidence") or {}).get("sha256")
    if not isinstance(digest,str) or len(digest)!=64 or any(c not in "0123456789abcdef" for c in digest):
        raise ValueError("invalid input fingerprint")
    data=center.canonical(result)
    if len(data)>center.MAX_REPORT_BYTES:
        raise ValueError("report exceeds storage bound")
    return digest,data.decode("utf-8")


@contextmanager
def report_stage(name):
    """Identify the failed stage without logging query text or private data."""
    try:
        yield
    except Exception as exc:
        print("BOB_INTRADAY_RESEARCH_STAGE stage="+name+
              " error="+type(exc).__name__,flush=True)
        raise


def run_once(db, *, now=None, headroom=None):
    """Use short transactions; release the archive connection before CPU work."""
    if not enabled():
        return dict(status="disabled")
    now=now or datetime.now(timezone.utc)
    if now.tzinfo is None:
        raise ValueError("aware clock required")
    local=now.astimezone(ZONE)
    if local.weekday()>=5 or local.hour!=20:
        return dict(status="outside_window")
    from closed_market_policy import closed_seconds
    if closed_seconds("gold", int(now.timestamp()*1000)):
        return dict(status="market_closed")
    headroom = headroom or preflight.headroom
    day=local.date()
    # A process mutex prevents duplicate work; DB unique key prevents duplicate
    # writes during overlapping instances. No old report can be overwritten.
    with _lock:
        if not headroom()["allowed"]:
            return dict(status="deferred_memory")
        with report_stage('lookup'), db() as conn:
            found=conn.execute("""SELECT 1 FROM bob_intraday_research_daily
                WHERE run_day=%s AND version=%s""",(day,center.VERSION)).fetchone()
            previous=conn.execute("""SELECT report FROM bob_intraday_research_daily
                WHERE run_day<%s AND version=%s ORDER BY run_day DESC LIMIT 1""",
                (day,center.VERSION)).fetchone() if not found else None
        if found:
            return dict(status="already_stored",day=day.isoformat())
        with report_stage('archive'), db() as conn:
            raw,provenance=archive.read_rows(conn,as_of=now)
        if not headroom()["allowed"]:
            return dict(status="deferred_memory")
        started=time.monotonic()
        with report_stage('calculation'):
            result=center.run(raw)
            result["archiveEvidence"]=provenance
            result["forwardReview"]=forward.advance(raw,result,previous[0] if previous else None,now=now)
        elapsed=time.monotonic()-started
        after=headroom()
        result["operatingSample"]=dict(calculationSeconds=round(elapsed,3),
            afterCalculation=after,sustainedHeadroomVerified=False)
        if not after["allowed"] or elapsed>preflight.MAX_CALC_SECONDS:
            return dict(status="deferred_resource_after_calculation",
                        calculationSeconds=round(elapsed,3))
        # Preserve a dated compact legacy summary in the immutable daily report.
        # Failure is explicit and cannot grant retirement or deletion.
        try:
            with db() as conn:
                with conn.transaction():
                    conn.execute("SET TRANSACTION READ ONLY")
                    conn.execute("SET LOCAL statement_timeout=\'1500ms\'")
                    conn.execute("SET LOCAL lock_timeout=\'200ms\'")
                    result["legacyReview"]=legacy.read_controls(conn,observed_at=now.isoformat())
        except Exception:
            result["legacyReview"]={"status":"unavailable","retirementPerformed":False}
        with report_stage('validation'):
            digest,data=validate_report(result)
        with report_stage('persist'), db() as conn:
            conn.execute("SET LOCAL statement_timeout='1500ms'")
            conn.execute("SET LOCAL lock_timeout='200ms'")
            stored=conn.execute("""INSERT INTO bob_intraday_research_daily
                (run_day,version,input_sha,status,report) VALUES(%s,%s,%s,%s,%s::jsonb)
                ON CONFLICT(run_day,version) DO NOTHING RETURNING run_day""",
                (day,center.VERSION,digest,result["status"],data)).fetchone()
        return dict(status="stored" if stored else "already_stored",
                    day=day.isoformat(),reportStatus=result["status"],
                    calculationSeconds=round(elapsed,3),archiveRows=len(raw))


def seconds_until_due():
    from idle_work_schedule import next_research_check
    if os.environ.get("BOB_INTRADAY_RESEARCH_EXECUTOR") == "external":
        return float("inf")
    active = enabled()
    if not active and os.environ.get(PROBE_FLAG) != "1":
        return float("inf")
    now = datetime.now(timezone.utc)
    done = (_last_day if active else _probe_day) == now.astimezone(ZONE).date()
    return next_research_check(now, _retry_at - time.monotonic() if active else 0, done)


def tick(db, *, now=None):
    """Call from an existing background loop, not a price or HTTP request."""
    global _last_day,_retry_at,_probe_day
    if os.environ.get("BOB_INTRADAY_RESEARCH_EXECUTOR") == "external":
        return
    now=now or datetime.now(timezone.utc)
    local=now.astimezone(ZONE)
    if not enabled():
        # Separate opt-in coverage-only observation, no new tables or worker.
        if (os.environ.get(PROBE_FLAG)== "1" and local.weekday()<5
                and local.hour==20 and _probe_day!=local.date()):
            _probe_day=local.date()
            try:
                result=preflight.probe(db,now=now,calculate=False)
                print("BOB_INTRADAY_RESEARCH_PREFLIGHT "+json.dumps(result,allow_nan=False),flush=True)
            except Exception as exc:
                print("BOB_INTRADAY_RESEARCH_PREFLIGHT error="+type(exc).__name__,flush=True)
        return
    if local.weekday()>=5 or local.hour!=20 or _last_day==local.date():
        return
    if time.monotonic()<_retry_at:
        return
    try:
        result=run_once(db,now=now)
        if result["status"] in ("stored","already_stored"):
            _last_day=local.date()
        else:
            _retry_at=time.monotonic()+900
        print("BOB_INTRADAY_RESEARCH status="+result["status"]+
              (" calculationSeconds="+str(result["calculationSeconds"]) if "calculationSeconds" in result else "")+
              (" reportStatus="+result["reportStatus"]+" archiveRows="+str(result["archiveRows"])
               if result["status"]=="stored" else ""),flush=True)
    except Exception as exc:
        _retry_at=time.monotonic()+900
        print("BOB_INTRADAY_RESEARCH error="+type(exc).__name__,flush=True)
