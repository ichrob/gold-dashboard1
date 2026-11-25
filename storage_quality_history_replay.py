"""Resumable review of retained display/DMI metric labels.

One bounded page in the existing quality worker, on weekends only and
only with fresh DB memory headroom. Checkpoints describe observed retained
rows; late insertions, cold pointers and original formula replay are separate.
No source mutation, archive authorization or new scheduler.
"""
from datetime import datetime, timezone
from zoneinfo import ZoneInfo
import hashlib
import json

import storage_quality_recheck as sample
from metric_quality import VERSION

PAGE = 128
DAY_MS = 86400000
MIN_BAR = -(2**63)
MAX_COUNT = 10**12
SCOPE = "retained-display-dmi-label-review-fixed-cutoff-not-formula-replay"
KEYS = tuple(sample.BUCKETS) + ("lateExcluded",)
_LOCK = "bob-quality-history-recheck-v1"
_SQL = """SELECT bar_at, checked_at, payload->>'status', payload->'metrics',
    payload->>'classificationVersion',
    (payload ? '_bobColdMetricV1' OR payload ? '_bobColdMetricV2')
    FROM bob_metric_checks
    WHERE version=%s AND scope=%s AND bar_at>%s AND bar_at<%s
    ORDER BY bar_at LIMIT %s"""


def empty():
    return {k: 0 for k in KEYS}


def valid_counts(counts):
    if (type(counts) is not dict or set(counts) != set(KEYS)
            or any(type(n) is not int or not 0 <= n <= MAX_COUNT
                   for n in counts.values())):
        return False
    n = counts["sampled"]
    return (counts["consistentMatched"] + counts["unavailable"]
            + counts["mismatch"] + counts["archivedOrUnknown"] == n
            and counts["storedMatched"] <= n
            and counts["newClassification"] <= n
            and counts["storedMatchedWithMissing"] <= counts["unavailable"]
            and counts["storedMatchedWithMismatch"] <= counts["mismatch"]
            and counts["consistentMatched"] + counts["storedMatchedWithMissing"]
            + counts["storedMatchedWithMismatch"] <= counts["storedMatched"])


def fold(scope, rows, before, lower, counts, chain):
    if (scope not in sample.SCOPES or not isinstance(rows, list)
            or len(rows) > PAGE or type(before) is not int
            or type(lower) is not int or not valid_counts(counts)
            or type(chain) is not str or len(chain) != 64):
        raise ValueError("Invalid bounded quality history page")
    digest = hashlib.sha256(bytes.fromhex(chain))
    result = dict(counts)
    for bar, checked, stored, metrics, classification, archived in rows:
        if (type(bar) is not int or not lower < bar < before
                or type(checked) is not int or type(archived) is not bool):
            raise ValueError("Invalid or out-of-order retained metric row")
        lower = bar
        effective = sample._classify(metrics) if not archived else None
        if not 0 <= checked < before:
            result["lateExcluded"] += 1
        else:
            result["sampled"] += 1
            if classification == "metric-status-v2":
                result["newClassification"] += 1
            if stored == "matched" and not archived:
                result["storedMatched"] += 1
            if effective == "matched" and stored == "matched":
                result["consistentMatched"] += 1
            elif effective == "unavailable":
                result["unavailable"] += 1
                if stored == "matched":
                    result["storedMatchedWithMissing"] += 1
            elif effective == "mismatch":
                result["mismatch"] += 1
                if stored == "matched":
                    result["storedMatchedWithMismatch"] += 1
            else:
                result["archivedOrUnknown"] += 1
        # Only the fixed identity and known labels, never original values.
        digest.update(json.dumps([VERSION,scope,bar,checked,
            stored if type(stored) is str and stored in ("matched","mismatch","unavailable") else None,
            effective, classification == "metric-status-v2", archived],
            separators=(",",":")).encode())
        digest.update(b"\n")
    if not valid_counts(result):
        raise ValueError("Invalid historical count reconciliation")
    return result, lower, digest.hexdigest()


def init(conn):
    conn.execute("""CREATE TABLE IF NOT EXISTS bob_quality_history_recheck (
        scope TEXT PRIMARY KEY, before_ms BIGINT NOT NULL,
        last_bar BIGINT NOT NULL, complete BOOLEAN NOT NULL DEFAULT false,
        counts JSONB NOT NULL, chain_sha256 TEXT NOT NULL,
        updated_at TIMESTAMPTZ NOT NULL DEFAULT now())""")


def capture(conn, now=None):
    """Atomic cursor/count advance; one scope, <=128 rows, fixed cutoff."""
    from psycopg.pq import TransactionStatus
    if not conn.autocommit or conn.info.transaction_status != TransactionStatus.IDLE:
        raise ValueError("Dedicated idle autocommit connection required")
    now = datetime.now(timezone.utc) if now is None else now
    if not isinstance(now, datetime) or now.tzinfo is None:
        raise ValueError("Timezone-aware clock required")
    cutoff = int(now.timestamp()*1000)//DAY_MS*DAY_MS
    if cutoff <= 0:
        raise ValueError("Invalid history cutoff")
    with conn.transaction():
        conn.execute("SET LOCAL statement_timeout='800ms'")
        conn.execute("SET LOCAL lock_timeout='200ms'")
        if conn.execute("SELECT pg_try_advisory_xact_lock(hashtext(%s))",
                        (_LOCK,)).fetchone() != (True,):
            return {"status":"busy","deletionAuthorized":False}
        inventory = conn.execute("""SELECT scope,before_ms FROM bob_quality_history_recheck
            ORDER BY scope LIMIT 13""").fetchall()
        if not inventory:
            conn.execute("""INSERT INTO bob_quality_history_recheck
                (scope,before_ms,last_bar,counts,chain_sha256)
                SELECT scope,%s,%s,%s::jsonb,%s FROM unnest(%s::text[]) AS s(scope)""",
                (cutoff,MIN_BAR,json.dumps(empty()),"0"*64,list(sample.SCOPES)))
        elif (len(inventory) != len(sample.SCOPES)
              or {x[0] for x in inventory} != set(sample.SCOPES)
              or len({x[1] for x in inventory}) != 1
              or type(inventory[0][1]) is not int
              or not 0 < inventory[0][1] <= cutoff
              or inventory[0][1] % DAY_MS):
            raise ValueError("Inconsistent fixed history checkpoint")
        row = conn.execute("""SELECT scope,before_ms,last_bar,counts,chain_sha256
            FROM bob_quality_history_recheck WHERE NOT complete
            ORDER BY updated_at,scope LIMIT 1 FOR UPDATE""").fetchone()
        if not row:
            return {"status":"retained-window-traversed","deletionAuthorized":False}
        scope,before,lower,counts,chain = row
        if scope not in sample.SCOPES or type(lower) is not int or lower >= before:
            raise ValueError("Invalid history cursor")
        rows = conn.execute(_SQL,(VERSION,scope,lower,before,PAGE)).fetchall()
        new_counts, new_lower, new_chain = fold(scope,rows,before,lower,counts,chain)
        done = len(rows) < PAGE
        conn.execute("""UPDATE bob_quality_history_recheck SET
            last_bar=%s,complete=%s,counts=%s::jsonb,chain_sha256=%s,updated_at=now()
            WHERE scope=%s""",(new_lower,done,json.dumps(new_counts),new_chain,scope))
    return {"status":"scope-traversed" if done else "page-recorded",
            "processed":len(rows),"deletionAuthorized":False}


def maybe_capture(conn, now=None):
    """Run only in the Zurich weekend window; never bypass resource gates."""
    now = datetime.now(timezone.utc) if now is None else now
    if not isinstance(now, datetime) or now.tzinfo is None:
        return {"status":"clock-unavailable"}
    local = now.astimezone(ZoneInfo("Europe/Zurich"))
    # Align with the existing conservative Zurich weekend maintenance window:
    # Saturday 00:00 through Sunday before 20:00, leaving Sunday evening free.
    if not (local.weekday() == 5 or (local.weekday() == 6 and local.hour < 20)):
        return {"status":"weekend-window-deferred"}
    if __import__("archive_worker").status().get("status") == "running":
        return {"status":"archive-running"}
    if __import__("render_memory_guard").report().get("status") != "memory-headroom-observed":
        return {"status":"memory-headroom-unavailable"}
    return capture(conn,now)


def project(value):
    """Return fixed aggregate progress; never a source or deletion proof."""
    missing = {"status":"not-observed"}
    if not isinstance(value,dict) or value.get("status") != "observed":
        return missing
    try:
        before = value["beforeMs"]
        groups = value["families"]
        if (type(before) is not int or not 0 < before <= 10**13
                or before % DAY_MS or type(groups) is not dict
                or set(groups) != set(sample.FAMILIES)):
            return missing
        out = {}
        for family in sample.FAMILIES:
            item = groups[family]
            done = item["completedScopes"]
            total = len([s for s in sample.SCOPES if s.startswith(family+":")])
            counts = item["counts"]
            if type(done) is not int or not 0 <= done <= total or not valid_counts(counts):
                return missing
            out[family] = {"completedScopes":done,"expectedScopes":total,
                           "counts":{k:counts[k] for k in KEYS}}
        done = sum(g["completedScopes"] for g in out.values())
        return {"status":"observed","beforeMs":before,"scope":SCOPE,"families":out,
                "completedScopes":done,"expectedScopes":len(sample.SCOPES),
                "retainedWindowTraversed":done==len(sample.SCOPES),
                "lateBackfillCoverageVerified":False,"independentFormulaReplayVerified":False,
                "fullHistoryVerified":False,"deletionAuthorized":False,"physicalBytesFreed":None}
    except (KeyError,TypeError,ValueError):
        return missing


def report(conn):
    try:
        with conn.transaction(force_rollback=True):
            conn.execute("SET LOCAL statement_timeout='500ms'")
            conn.execute("SET LOCAL lock_timeout='200ms'")
            rows = conn.execute("""SELECT scope,before_ms,complete,counts
                FROM bob_quality_history_recheck ORDER BY scope LIMIT 13""").fetchall()
        if (len(rows) != len(sample.SCOPES)
                or {r[0] for r in rows} != set(sample.SCOPES)
                or len({r[1] for r in rows}) != 1):
            return {"status":"not-observed"}
        groups={f:{"completedScopes":0,"counts":empty()} for f in sample.FAMILIES}
        for scope,before,done,counts in rows:
            if type(done) is not bool or not valid_counts(counts):
                return {"status":"not-observed"}
            group=groups[scope.split(":")[0]]
            group["completedScopes"] += int(done)
            for k in KEYS:
                group["counts"][k] += counts[k]
        return project({"status":"observed","beforeMs":rows[0][1],"families":groups})
    except Exception:
        return {"status":"not-observed"}
