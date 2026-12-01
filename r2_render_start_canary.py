"""Opt-in single Render archive canary; not registered with production startup.

Requires explicit, short-lived activation and a durable local claim before
sending the fixed synthetic request. Never enables archival or source deletion.
"""
import os
import re
import time

from r2_render_bridge_probe import PROBE, probe_once


def run_start_canary(claim_once, *, environ=None, now=None, send=probe_once):
    env = os.environ if environ is None else environ
    if env.get("BOB_R2_CANARY_ON_START") != "1":
        return "disabled"
    if env.get("BOB_R2_CANARY_COST_APPROVED") != "1":
        return "cost-approval-missing"
    current = int(time.time()) if now is None else now
    expiry = env.get("BOB_R2_CANARY_EXPIRES_UNIX", "")
    if (type(current) is not int or not re.fullmatch(r"[0-9]{1,11}", expiry)
            or not current < int(expiry) <= current + 900):
        return "activation-expired-or-invalid"
    origin = env.get("BOB_R2_CANARY_ORIGIN", "")
    key_hex = env.get("BOB_R2_CANARY_KEY_HEX", "")
    if not re.fullmatch(r"https://bob-render-archive-canary\.[a-z0-9-]+\.workers\.dev", origin):
        return "origin-invalid"
    if not re.fullmatch(r"[0-9a-f]{64}", key_hex):
        return "dedicated-key-missing"
    # This callback must durably claim the fixed ID across all restarts
    # and instances; failure or a duplicate must never cause network traffic.
    try:
        if claim_once(PROBE) is not True:
            return "already-claimed-or-unverified"
    except Exception:
        return "claim-unverified"
    try:
        status = send(origin, bytes.fromhex(key_hex), verified_origin=origin, enabled=True)
    except Exception:
        return "probe-unconfirmed-no-retry"
    if status == "synthetic-probe-confirmed":
        return status
    return "probe-unconfirmed-no-retry"


def init_claim_table(conn):
    """Explicit isolated setup; never called by the start canary."""
    conn.execute("""CREATE TABLE IF NOT EXISTS bob_r2_render_canary_claim_v1 (
        probe TEXT PRIMARY KEY CHECK(probe = 'bob-r2-render-canary-v1'),
        claimed_at TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp()
    )""")


def claim_postgres_once(conn, probe):
    """Commit fixed-ID admission on a dedicated idle autocommit connection."""
    if probe != PROBE or not getattr(conn,"autocommit",False) or conn.info.transaction_status != 0:
        return False
    with conn.transaction():
        conn.execute("SET LOCAL lock_timeout = '2s'")
        conn.execute("SET LOCAL statement_timeout = '5s'")
        row=conn.execute("""INSERT INTO bob_r2_render_canary_claim_v1 (probe)
            VALUES (%s) ON CONFLICT(probe) DO NOTHING RETURNING probe""",(probe,)).fetchone()
    return row == (PROBE,)
