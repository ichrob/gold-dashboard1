"""Isolated PostgreSQL reservation prototype for one controlled R2 account.

This module is not connected to any live worker or provider. Use one dedicated
shared database and an autocommit connection; all account writers must use the
same ledger. The snapshot must already cover external usage and delayed
provider reporting. Reservations are intentionally double-counted against
subsequent observations, never refunded automatically, and never reset at
month rollover until a separately verified reconciliation mechanism exists.
A reservation is not an upload, a retry permission, or a provider hard cap.
"""
import re
from datetime import datetime, timezone
from dataclasses import replace

from r2_archive_admission import R2Budget, r2_admission

_LOCK_KEY = "bob_r2_account_budget_v1"


def init_ledger(conn):
    """Explicit isolated setup only; never invoked automatically by reserve."""
    conn.execute("""CREATE TABLE IF NOT EXISTS bob_r2_budget_reservations (
        reservation_id TEXT PRIMARY KEY,
        period_start TIMESTAMPTZ NOT NULL,
        period_end TIMESTAMPTZ NOT NULL,
        reserved_at TIMESTAMPTZ NOT NULL,
        bytes BIGINT NOT NULL CHECK (bytes >= 0),
        class_a BIGINT NOT NULL CHECK (class_a >= 0),
        class_b BIGINT NOT NULL CHECK (class_b >= 0)
    )""")


def _calendar_period(now):
    start = datetime(now.year, now.month, 1, tzinfo=timezone.utc)
    end = datetime(now.year + (now.month == 12),
                   1 if now.month == 12 else now.month + 1, 1,
                   tzinfo=timezone.utc)
    return start, end


def reserve(conn, snapshot, reservation_id, *, added_bytes=0, class_a=0, class_b=0):
    """Commit one new budget reservation before any possible network operation.

    Duplicate IDs are never reusable authorizations, even after ambiguous
    completion. Database errors raise; caller must treat them as denied.
    Requires trusted snapshot provenance and no outer transaction.
    """
    if not getattr(conn, "autocommit", False) or conn.info.transaction_status != 0:
        return "dedicated-autocommit-connection-required"
    if not isinstance(reservation_id, str) or not re.fullmatch(
            r"[A-Za-z0-9_-]{1,96}", reservation_id):
        return "invalid-reservation-id"
    if any(type(n) is not int or n < 0 for n in (added_bytes, class_a, class_b)):
        return "invalid-budget"
    if class_a + class_b == 0:
        return "no-operations-reserved"
    with conn.transaction():
        conn.execute("SET TRANSACTION ISOLATION LEVEL READ COMMITTED")
        conn.execute("SET LOCAL lock_timeout = '2s'")
        conn.execute("SET LOCAL statement_timeout = '5s'")
        conn.execute("SELECT pg_advisory_xact_lock(hashtextextended(%s, 0))",
                     (_LOCK_KEY,))
        now = conn.execute("SELECT clock_timestamp()").fetchone()[0].astimezone(timezone.utc)
        decision = r2_admission(snapshot, now, added_bytes=added_bytes,
                                class_a=class_a, class_b=class_b)
        if decision != "allowed":
            return decision
        start, end = _calendar_period(now)
        if (snapshot.period_start, snapshot.period_end) != (start, end):
            return "billing-period-unverified"
        prior = conn.execute("""SELECT 1 FROM bob_r2_budget_reservations
            WHERE period_start <> %s OR period_end <> %s LIMIT 1""",
                             (start, end)).fetchone()
        if prior:
            return "period-reconciliation-required"
        if conn.execute("""SELECT 1 FROM bob_r2_budget_reservations
                WHERE reservation_id = %s""", (reservation_id,)).fetchone():
            return "reservation-already-consumed"
        sums = conn.execute("""SELECT COALESCE(SUM(bytes),0),
            COALESCE(SUM(class_a),0), COALESCE(SUM(class_b),0)
            FROM bob_r2_budget_reservations""").fetchone()
        effective = replace(snapshot,
                            peak_bytes_upper=snapshot.peak_bytes_upper+int(sums[0]),
                            class_a_upper=snapshot.class_a_upper+int(sums[1]),
                            class_b_upper=snapshot.class_b_upper+int(sums[2]))
        decision = r2_admission(effective, now, added_bytes=added_bytes,
                                class_a=class_a, class_b=class_b)
        if decision != "allowed":
            return decision
        conn.execute("""INSERT INTO bob_r2_budget_reservations
            (reservation_id, period_start, period_end, reserved_at, bytes, class_a, class_b)
            VALUES (%s,%s,%s,%s,%s,%s,%s)""",
                     (reservation_id, start, end, now, added_bytes, class_a, class_b))
    return "reserved"
