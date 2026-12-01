"""Isolated durable producer for derived research queue hints.

No provider connection, scheduler, runtime migration or consumer is enabled.
A committed claim is never reused, including after crash or ambiguous send.
Only a separately verified account-wide budget reservation may permit a send.
An accepted queue message is not evidence of a completed research job.
"""
import hashlib

from cloudflare_research_extension import job_message

MAX_JOBS = 1024
_LOCK = "bob_research_outbox_v1"


def _require_connection(conn):
    if not getattr(conn, "autocommit", False) or conn.info.transaction_status != 0:
        raise ValueError("dedicated-autocommit-connection-required")


def init_outbox(conn):
    """Explicit isolated setup; never called by dispatch."""
    _require_connection(conn)
    conn.execute("""CREATE TABLE IF NOT EXISTS bob_research_outbox_v1 (
        job_id TEXT PRIMARY KEY CHECK(length(job_id)=64),
        payload TEXT NOT NULL CHECK(length(payload)<=2048),
        state TEXT NOT NULL CHECK(state IN
            ('ready','dispatching','sent','denied','unconfirmed')),
        created_at TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp(),
        changed_at TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp()
    )""")
    conn.execute("""CREATE INDEX IF NOT EXISTS bob_research_outbox_v1_ready
        ON bob_research_outbox_v1(created_at,job_id) WHERE state='ready'""")


def enqueue(conn, record_id, job_kind, *, catalog_readback_verified=False,
            external_scope_approved=False):
    """Enqueue a fixed, reconstructible hint only after exact catalog readback."""
    _require_connection(conn)
    if catalog_readback_verified is not True or external_scope_approved is not True:
        raise ValueError("catalog-or-scope-unverified")
    payload = job_message(record_id, job_kind)
    job_id = hashlib.sha256(payload).hexdigest()
    with conn.transaction():
        conn.execute("SET TRANSACTION ISOLATION LEVEL READ COMMITTED")
        conn.execute("SET LOCAL lock_timeout = '2s'")
        conn.execute("SET LOCAL statement_timeout = '5s'")
        conn.execute("SELECT pg_advisory_xact_lock(hashtextextended(%s,0))", (_LOCK,))
        row = conn.execute("""SELECT payload FROM bob_research_outbox_v1
            WHERE job_id=%s""", (job_id,)).fetchone()
        if row is not None:
            if row[0] != payload.decode("ascii"):
                raise ValueError("job-identity-mismatch")
            return job_id
        count = conn.execute("""SELECT count(*) FROM
            (SELECT 1 FROM bob_research_outbox_v1 LIMIT %s) AS bounded""",
            (MAX_JOBS,)).fetchone()[0]
        if count >= MAX_JOBS:
            raise ValueError("outbox-cap-reached")
        conn.execute("""INSERT INTO bob_research_outbox_v1(job_id,payload,state)
            VALUES (%s,%s,'ready')""", (job_id,payload.decode("ascii")))
    return job_id


def _claim(conn):
    _require_connection(conn)
    with conn.transaction():
        conn.execute("SET LOCAL lock_timeout = '2s'")
        conn.execute("SET LOCAL statement_timeout = '5s'")
        row = conn.execute("""WITH candidate AS (
            SELECT job_id FROM bob_research_outbox_v1 WHERE state='ready'
            ORDER BY created_at,job_id LIMIT 1 FOR UPDATE SKIP LOCKED
        ) UPDATE bob_research_outbox_v1 AS o
        SET state='dispatching',changed_at=clock_timestamp()
        FROM candidate WHERE o.job_id=candidate.job_id
        RETURNING o.job_id,o.payload""").fetchone()
    return row


def _finish(conn, job_id, state):
    _require_connection(conn)
    if state not in ("sent","denied","unconfirmed"):
        raise ValueError("invalid-terminal-state")
    with conn.transaction():
        conn.execute("SET LOCAL lock_timeout = '2s'")
        conn.execute("SET LOCAL statement_timeout = '5s'")
        row = conn.execute("""UPDATE bob_research_outbox_v1
            SET state=%s,changed_at=clock_timestamp()
            WHERE job_id=%s AND state='dispatching' RETURNING job_id""",
            (state,job_id)).fetchone()
        if row is None:
            raise RuntimeError("dispatch-state-unconfirmed")


def dispatch_one(conn, *, reserve, send_once, provider_ready=False,
                 free_plan_verified=False, external_scope_approved=False):
    """Claim once, reserve one bounded producer operation, then send once.

    The send callback must be a verified single-request transport with no
    redirects/retries. The reservation callback must independently account
    for all applicable usage and other clients. Consumers need separate
    admission and durable idempotency before they can execute a hint.
    """
    _require_connection(conn)
    if not all(x is True for x in (provider_ready,free_plan_verified,external_scope_approved)):
        return {"status":"deferred"}
    claimed = _claim(conn)
    if claimed is None:
        return {"status":"empty"}
    job_id,payload = claimed
    encoded = payload.encode("ascii")
    if len(encoded)>2048 or hashlib.sha256(encoded).hexdigest()!=job_id:
        _finish(conn,job_id,"denied")
        return {"status":"denied","jobId":job_id}
    try:
        decision = reserve("queue-"+job_id, producer_operations=1,
                           payload_bytes=len(encoded))
    except Exception:
        _finish(conn,job_id,"unconfirmed")
        return {"status":"unconfirmed","jobId":job_id}
    if decision != "reserved":
        _finish(conn,job_id,"denied")
        return {"status":"denied","jobId":job_id}
    try:
        accepted = send_once(encoded)
    except Exception:
        accepted = False
    state = "sent" if accepted is True else "unconfirmed"
    _finish(conn,job_id,state)
    return {"status":state,"jobId":job_id,"researchCompleted":False}
