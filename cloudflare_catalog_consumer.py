"""Bounded catalog-refresh consumer and acknowledgment admission.

Explicit pilot only. No scheduler, provider pull, runtime migration, research
calculation or external call is enabled. Only the existing catalog-refresh
job is implemented; other job kinds must remain pending for their real
handlers. A verified catalog result is not a completed strategy study.
"""
import hashlib
import json
import re

from cloudflare_queue_transport import parse_hint, accept_verified_hint
from cloudflare_research_extension import catalog_record

MAX_RESULTS = 1024
MAX_ACK_ATTEMPTS = 1024


def _require_connection(conn):
    if not getattr(conn, "autocommit", False) or conn.info.transaction_status != 0:
        raise ValueError("dedicated-autocommit-connection-required")


def init_consumer(conn):
    _require_connection(conn)
    conn.execute("""CREATE TABLE IF NOT EXISTS bob_catalog_job_results_v1 (
        job_id TEXT PRIMARY KEY CHECK(length(job_id)=64),
        record_id TEXT NOT NULL CHECK(length(record_id)=64),
        result_json TEXT NOT NULL CHECK(length(result_json)<=2048),
        result_sha256 TEXT NOT NULL CHECK(length(result_sha256)=64),
        completed_at TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp()
    )""")
    conn.execute("""CREATE TABLE IF NOT EXISTS bob_catalog_ack_attempts_v1 (
        lease_digest TEXT PRIMARY KEY CHECK(length(lease_digest)=64),
        job_id TEXT NOT NULL REFERENCES bob_catalog_job_results_v1(job_id),
        state TEXT NOT NULL CHECK(state IN ('claimed','denied','acked','unconfirmed')),
        created_at TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp()
    )""")


def _lock(conn):
    conn.execute("SET TRANSACTION ISOLATION LEVEL READ COMMITTED")
    conn.execute("SET LOCAL lock_timeout='2s'")
    conn.execute("SET LOCAL statement_timeout='5s'")
    conn.execute("SELECT pg_advisory_xact_lock(hashtextextended(%s,0))",
                 ("bob_catalog_consumer_v1",))


def _canonical(value):
    return json.dumps(value,sort_keys=True,separators=(",",":"),
                      ensure_ascii=True,allow_nan=False)


def process_catalog_refresh(conn,payload,record,*,scope_approved=False):
    """Verify a dispatched catalog hint, and persist the deterministic result.

    The local producer row and the exact readback record are required. A
    crash after receipt but before result is safe to resume; the operation
    is pure and the same result can be committed only once. No ack here.
    """
    _require_connection(conn)
    if scope_approved is not True:
        raise ValueError("scope-unverified")
    job_id,hint=parse_hint(payload)
    if hint["job_kind"]!="catalog-refresh":
        return {"status":"handler-unavailable","researchCompleted":False}
    # Validate full identity before recording any receipt or result.
    try:
        if not isinstance(record,(tuple,list)) or len(record)!=5:
            raise ValueError("invalid-record")
        summary=json.loads(record[4])
        expected=catalog_record(record[1],summary,source_verified=True,
                                external_scope_approved=True)
    except (ValueError,TypeError,IndexError):
        raise ValueError("catalog-record-unverified") from None
    if tuple(record)!=expected or hint["record_id"]!=record[0]:
        raise ValueError("catalog-identity-mismatch")
    with conn.transaction():
        _lock(conn)
        origin=conn.execute("""SELECT payload,state FROM bob_research_outbox_v1
            WHERE job_id=%s""",(job_id,)).fetchone()
        if (origin is None or origin[0]!=payload.decode("ascii") or
                origin[1] not in ("dispatching","sent","unconfirmed")):
            raise ValueError("origin-job-unverified")
    # The receipt function commits independently; duplicate delivery is safe.
    accept_verified_hint(conn,payload,record,scope_approved=True)
    result={"v":1,"kind":"catalog-validation","recordId":record[0],
            "recordKind":record[1],"contentSha256":record[3],
            "summaryBytes":len(record[4].encode("ascii")),
            "topLevelFields":len(summary)}
    encoded=_canonical(result)
    digest=hashlib.sha256(encoded.encode("ascii")).hexdigest()
    with conn.transaction():
        _lock(conn)
        receipt=conn.execute("""SELECT record_id,payload_sha256
            FROM bob_research_hint_receipts_v1 WHERE job_id=%s""",(job_id,)).fetchone()
        if receipt is None or tuple(receipt)!=(record[0],job_id):
            raise ValueError("receipt-unverified")
        prior=conn.execute("""SELECT record_id,result_json,result_sha256
            FROM bob_catalog_job_results_v1 WHERE job_id=%s""",(job_id,)).fetchone()
        if prior is not None:
            if tuple(prior)!=(record[0],encoded,digest):
                raise ValueError("result-identity-mismatch")
            duplicate=True
        else:
            count=conn.execute("""SELECT count(*) FROM
                (SELECT 1 FROM bob_catalog_job_results_v1 LIMIT %s) AS bounded""",
                (MAX_RESULTS,)).fetchone()[0]
            if count>=MAX_RESULTS:
                raise ValueError("result-cap-reached")
            conn.execute("""INSERT INTO bob_catalog_job_results_v1
                (job_id,record_id,result_json,result_sha256) VALUES (%s,%s,%s,%s)""",
                (job_id,record[0],encoded,digest))
            duplicate=False
    return {"status":"catalog-validated","jobId":job_id,"resultSha256":digest,
            "duplicate":duplicate,"catalogCompleted":True,"researchCompleted":False}


def acknowledge_completed(conn,job_id,lease_id,*,reserve,ack_once,
                          provider_ready=False,free_plan_verified=False,
                          lease_binding_verified=False):
    """Ack one verified delivery only after its result is durable.

    Caller must independently verify that the opaque lease belongs to this
    exact delivered job and reserve the full provider-operation budget.
    Store only the lease hash. A crash or ambiguous ack never retries that
    lease. The actual queue transport is injected, not installed here.
    """
    _require_connection(conn)
    if not all(v is True for v in (provider_ready,free_plan_verified,lease_binding_verified)):
        return "deferred"
    if not isinstance(job_id,str) or not re.fullmatch("[0-9a-f]{64}",job_id):
        raise ValueError("invalid-job-id")
    if not isinstance(lease_id,str) or not re.fullmatch(r"[A-Za-z0-9_.~+/=-]{1,4096}",lease_id):
        raise ValueError("invalid-lease")
    lease_hash=hashlib.sha256(lease_id.encode("ascii")).hexdigest()
    with conn.transaction():
        _lock(conn)
        result=conn.execute("""SELECT result_json,result_sha256,record_id
            FROM bob_catalog_job_results_v1 WHERE job_id=%s""",(job_id,)).fetchone()
        if result is None:
            return "result-unavailable"
        if hashlib.sha256(result[0].encode("ascii")).hexdigest()!=result[1]:
            return "result-corrupt"
        parsed=json.loads(result[0])
        if (not isinstance(parsed,dict) or parsed.get("kind")!="catalog-validation"
                or parsed.get("recordId")!=result[2]):
            return "result-corrupt"
        receipt=conn.execute("""SELECT record_id,payload_sha256
            FROM bob_research_hint_receipts_v1 WHERE job_id=%s""",(job_id,)).fetchone()
        if receipt is None or tuple(receipt)!=(result[2],job_id):
            return "receipt-unverified"
        if conn.execute("""SELECT 1 FROM bob_catalog_ack_attempts_v1
            WHERE lease_digest=%s""",(lease_hash,)).fetchone():
            return "lease-already-claimed"
        count=conn.execute("""SELECT count(*) FROM
            (SELECT 1 FROM bob_catalog_ack_attempts_v1 LIMIT %s) AS bounded""",
            (MAX_ACK_ATTEMPTS,)).fetchone()[0]
        if count>=MAX_ACK_ATTEMPTS:
            return "ack-cap-reached"
        conn.execute("""INSERT INTO bob_catalog_ack_attempts_v1(lease_digest,job_id,state)
            VALUES (%s,%s,'claimed')""",(lease_hash,job_id))
    try:
        decision=reserve("ack-"+lease_hash,ack_operations=1)
    except Exception:
        decision=None
    if decision=="reserved":
        try:
            ok=ack_once(lease_id) is True
        except Exception:
            ok=False
        state="acked" if ok else "unconfirmed"
    else:
        state="denied" if decision is not None else "unconfirmed"
    with conn.transaction():
        _lock(conn)
        row=conn.execute("""UPDATE bob_catalog_ack_attempts_v1 SET state=%s
            WHERE lease_digest=%s AND job_id=%s AND state='claimed'
            RETURNING lease_digest""",(state,lease_hash,job_id)).fetchone()
        if row is None:
            raise RuntimeError("ack-state-unconfirmed")
    return state
