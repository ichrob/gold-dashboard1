"""Restricted Cloudflare Queue transport and durable receipt for catalog hints.

No provider credentials are discovered, no runtime worker is activated, and
no external budget is assumed. The caller reserves actual account usage
before each network operation. Receipt verification is not research execution.
"""
import hashlib
import json
import re
import urllib.request

from cloudflare_research_extension import job_message, catalog_record

MAX_RESPONSE = 128 * 1024
MAX_RECEIPTS = 1024


def parse_hint(payload):
    if type(payload) is not bytes or not 0 < len(payload) <= 2048:
        raise ValueError("invalid-hint-size")
    try:
        value = json.loads(payload)
    except (UnicodeError, ValueError):
        raise ValueError("invalid-hint-json") from None
    if (not isinstance(value, dict) or set(value) != {"v", "record_id", "job_kind"}
            or type(value["v"]) is not int or value["v"] != 1):
        raise ValueError("invalid-hint-schema")
    canonical = job_message(value["record_id"], value["job_kind"])
    if canonical != payload:
        raise ValueError("noncanonical-hint")
    return hashlib.sha256(payload).hexdigest(), value


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


class QueueProducer:
    """One fixed send endpoint, no automatic retries, redirects or proxy."""

    def __init__(self, account_id, queue_id, token):
        for value in (account_id, queue_id):
            if not isinstance(value, str) or not re.fullmatch("[0-9a-f]{32}", value):
                raise ValueError("invalid-provider-id")
        if not isinstance(token, str) or not re.fullmatch(r"[A-Za-z0-9_-]{16,256}", token):
            raise ValueError("invalid-token")
        self._url = ("https://api.cloudflare.com/client/v4/accounts/" + account_id
                     + "/queues/" + queue_id + "/messages")
        self._token = token

    def send_once(self, payload):
        parse_hint(payload)
        data = json.dumps({"body":payload.decode("ascii"),"content_type":"text"},
                          separators=(",",":")).encode("ascii")
        req = urllib.request.Request(self._url, data=data, method="POST", headers={
            "Authorization":"Bearer "+self._token,"Content-Type":"application/json"})
        try:
            opener = urllib.request.build_opener(urllib.request.ProxyHandler({}),_NoRedirect())
            with opener.open(req,timeout=15) as response:
                raw = response.read(MAX_RESPONSE+1)
            if len(raw)>MAX_RESPONSE:
                return False
            result = json.loads(raw)
            return isinstance(result,dict) and result.get("success") is True and not result.get("errors")
        except Exception:
            return False


def _require_connection(conn):
    if not getattr(conn,"autocommit",False) or conn.info.transaction_status!=0:
        raise ValueError("dedicated-autocommit-connection-required")


def init_receipts(conn):
    _require_connection(conn)
    conn.execute("""CREATE TABLE IF NOT EXISTS bob_research_hint_receipts_v1 (
        job_id TEXT PRIMARY KEY CHECK(length(job_id)=64),
        record_id TEXT NOT NULL CHECK(length(record_id)=64),
        payload_sha256 TEXT NOT NULL CHECK(length(payload_sha256)=64),
        received_at TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp()
    )""")


def accept_verified_hint(conn,payload,record,*,scope_approved=False):
    """Persist only a validated hint and exact immutable catalog identity.

    The supplied catalog record must come from an independently authorized
    readback. No external requests, research computation, trade, or ack here.
    Duplicate valid deliveries return the same receipt without extra writes.
    """
    _require_connection(conn)
    if scope_approved is not True:
        raise ValueError("scope-unverified")
    job_id,value=parse_hint(payload)
    if not isinstance(record,(tuple,list)) or len(record)!=5:
        raise ValueError("catalog-record-unverified")
    try:
        summary=json.loads(record[4])
        expected=catalog_record(record[1],summary,source_verified=True,
                                external_scope_approved=True)
    except (ValueError,TypeError,IndexError):
        raise ValueError("catalog-record-unverified") from None
    if tuple(record)!=expected or record[0]!=value["record_id"]:
        raise ValueError("catalog-identity-mismatch")
    with conn.transaction():
        conn.execute("SET LOCAL lock_timeout='2s'")
        conn.execute("SET LOCAL statement_timeout='5s'")
        conn.execute("SELECT pg_advisory_xact_lock(hashtextextended(%s,0))",
                     ("bob_research_hint_receipts_v1",))
        row=conn.execute("""SELECT record_id,payload_sha256
            FROM bob_research_hint_receipts_v1 WHERE job_id=%s""",(job_id,)).fetchone()
        if row is not None:
            if tuple(row)!=(record[0],job_id):
                raise ValueError("receipt-identity-mismatch")
            return {"jobId":job_id,"persisted":True,"duplicate":True,
                    "researchCompleted":False}
        count=conn.execute("""SELECT count(*) FROM
            (SELECT 1 FROM bob_research_hint_receipts_v1 LIMIT %s) AS bounded""",
            (MAX_RECEIPTS,)).fetchone()[0]
        if count>=MAX_RECEIPTS:
            raise ValueError("receipt-cap-reached")
        conn.execute("""INSERT INTO bob_research_hint_receipts_v1
            (job_id,record_id,payload_sha256) VALUES (%s,%s,%s)""",
            (job_id,record[0],job_id))
    return {"jobId":job_id,"persisted":True,"duplicate":False,
            "researchCompleted":False}
