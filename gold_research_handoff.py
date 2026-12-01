"""Bounded private report handoff. All market queries are fixed and source-isolated."""
import base64
import hashlib
import os
import time
from datetime import datetime, timezone

import gold_research_daily as daily

PATH = "/intraday-research/handset"
PAGE = 128


def signed_message(stamp, body):
    return f"{stamp}\nPOST\n{PATH}\n{hashlib.sha256(body).hexdigest()}".encode()


def authorized(headers, body):
    from cryptography.exceptions import InvalidSignature
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import padding
    public = os.environ.get("BOB_RESEARCH_DEVICE_PUBLIC_KEY", "")
    stamp = headers.get("X-Device-Time", "")
    if not public or not stamp.isascii() or not stamp.isdigit() or len(stamp) != 10 or abs(time.time()-int(stamp)) > 60:
        return False
    try:
        key = serialization.load_der_public_key(base64.b64decode(public, validate=True))
        signature = base64.b64decode(headers.get("X-Device-Signature", ""), validate=True)
        key.verify(signature, signed_message(stamp, body), padding.PKCS1v15(), hashes.SHA256())
    except (InvalidSignature, TypeError, ValueError):
        return False
    return True


def handle(db, payload, now):
    from closed_market_policy import closed_seconds
    action = payload.get("action")
    if action == "ping":
        return {"status": "paired"}
    cutoff = payload.get("cutoff")
    if type(cutoff) is not int or not 0 <= now.timestamp()-cutoff <= 1200:
        raise ValueError("Invalid archive cutoff")
    at = datetime.fromtimestamp(cutoff, timezone.utc)
    local = at.astimezone(daily.ZONE)
    if not daily.enabled() or local.weekday() >= 5 or local.hour != 20 or closed_seconds("gold", cutoff*1000):
        return {"status": "market_closed"}
    with db() as conn:
        if action != "store":
            conn.execute("SET TRANSACTION READ ONLY")
        conn.execute("SET LOCAL statement_timeout='1500ms'")
        conn.execute("SET LOCAL lock_timeout='200ms'")
        if action == "start":
            found = conn.execute("SELECT 1 FROM bob_intraday_research_daily WHERE run_day=%s AND version=%s",
                                 (local.date(), daily.center.VERSION)).fetchone()
            if found:
                return {"status": "already_stored"}
            prev = conn.execute("SELECT report->'forwardReview' FROM bob_intraday_research_daily WHERE run_day<%s AND version=%s ORDER BY run_day DESC LIMIT 1",
                                (local.date(), daily.center.VERSION)).fetchone()
            return {"status":"ready", "previous":{"forwardReview":prev[0]} if prev else None}
        if action == "page":
            cursor = payload.get("before")
            boundary = cutoff*1000-60000
            params = [daily.archive.SOURCE, boundary, at]
            clause = ""
            if cursor is not None:
                if (not isinstance(cursor,list) or len(cursor)!=2 or type(cursor[0]) is not int
                        or not 0 < cursor[0] <= boundary or not isinstance(cursor[1],str) or len(cursor[1])>256):
                    raise ValueError("Invalid archive cursor")
                clause = " AND (open_time,fingerprint)<(%s,%s)"
                params.extend(cursor)
            rows = conn.execute("SELECT open_time,fingerprint,payload FROM bob_candle_evidence WHERE source_key=%s AND open_time<=%s AND recorded_at<=%s"
                                + clause + " ORDER BY open_time DESC,fingerprint DESC LIMIT %s", (*params,PAGE)).fetchall()
            return {"rows":rows}
        if action == "store":
            result = payload["report"]
            daily.validate_report(result)
            try:
                with conn.transaction():
                    result["legacyReview"] = daily.legacy.read_controls(conn, observed_at=at.isoformat())
            except Exception:
                result["legacyReview"] = {"status":"unavailable","retirementPerformed":False}
            digest, data = daily.validate_report(result)
            stored = conn.execute("""INSERT INTO bob_intraday_research_daily(run_day,version,input_sha,status,report)
                VALUES(%s,%s,%s,%s,%s::jsonb) ON CONFLICT(run_day,version) DO NOTHING RETURNING run_day""",
                (local.date(), daily.center.VERSION, digest, result["status"], data)).fetchone()
            return {"status":"stored" if stored else "already_stored"}
    raise ValueError("Unknown report operation")
