"""D1 daily pilot quota ledger; explicit setup, never auto-activated.

All D1 clients for this account must share the same durable ledger and an
independently verified usage snapshot covering delayed and external usage.
Conservative estimates are not provider billing guarantees. No automatic
refunds, reconciliation, rollover or provider requests are performed here.
"""
import re
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone

ACCOUNT_STORAGE_CAP = 4_500_000_000
PILOT_STORAGE_CAP = 16 * 1024 * 1024
READ_CAP = 4_500_000
WRITE_CAP = 58_000  # internal operational target; 2,000 below the 60k boundary
REQUEST_CAP = 1_000  # internal limit, not a Cloudflare billing quota
MAX_AGE = timedelta(minutes=5)
ROLLOVER_GUARD = timedelta(minutes=2)
LOCK_KEY = "bob_d1_account_budget_v1"


@dataclass(frozen=True)
class D1Budget:
    observed_at: datetime
    day_start: datetime
    requests_upper: int
    rows_read_upper: int
    rows_written_upper: int
    account_storage_upper: int
    catalog_storage_upper: int
    coverage_verified: bool = False
    free_plan_verified: bool = False
    catalog_schema_verified: bool = False
    # Upper bound for all remaining essential writes, including in-flight
    # and index/trigger amplification, independent of already counted usage.
    # Unknown never authorizes new OPTIONAL writing. This pilot does not
    # gate essential writers or grant budget to other clients.
    essential_future_writes_upper: int | None = None


def day_start(now):
    return now.astimezone(timezone.utc).replace(hour=0, minute=0,
                                               second=0, microsecond=0)


def admission(snapshot, now, *, requests, rows_read, rows_written,
              storage_bytes, reserved=(0, 0, 0, 0)):
    """Pure admission check; reserved totals include all earlier commitments."""
    if not isinstance(snapshot, D1Budget):
        return "usage-unavailable"
    clocks = (now, snapshot.observed_at, snapshot.day_start)
    if any(not isinstance(t, datetime) or t.utcoffset() is None for t in clocks):
        return "invalid-clock"
    now = now.astimezone(timezone.utc)
    start = day_start(now)
    if snapshot.day_start != start:
        return "billing-period-unverified"
    if not start <= snapshot.observed_at <= now or now-snapshot.observed_at > MAX_AGE:
        return "usage-stale-or-future"
    if now >= start + timedelta(days=1) - ROLLOVER_GUARD:
        return "rollover-guard"
    if not all(v is True for v in (snapshot.coverage_verified,
                                    snapshot.free_plan_verified,
                                    snapshot.catalog_schema_verified)):
        return "coverage-unverified"
    values = (requests, rows_read, rows_written, storage_bytes,
              snapshot.requests_upper, snapshot.rows_read_upper,
              snapshot.rows_written_upper, snapshot.account_storage_upper,
              snapshot.catalog_storage_upper)
    if (not isinstance(reserved, tuple) or len(reserved) != 4
            or any(type(v) is not int or v < 0 for v in values + reserved)):
        return "invalid-budget"
    if requests == 0 or (storage_bytes > 0 and rows_written == 0):
        return "invalid-reservation"
    req, reads, writes, stored = reserved
    if snapshot.requests_upper + req + requests > REQUEST_CAP:
        return "request-cap"
    if snapshot.rows_read_upper + reads + rows_read > READ_CAP:
        return "read-cap"
    # Optional catalog writes may use only the room left after protecting
    # the independently bounded essential remainder of today's UTC day.
    # No new D1 accounting writes, optimistic zero or automatic rollover.
    essential = snapshot.essential_future_writes_upper
    if rows_written:
        if type(essential) is not int or not 0 < essential <= WRITE_CAP:
            return "essential-write-reserve-unverified"
        if snapshot.rows_written_upper + writes + rows_written + essential > WRITE_CAP:
            return "write-cap"
    elif snapshot.rows_written_upper + writes > WRITE_CAP:
        # Above target, even optional reads keep the pre-existing fail-closed
        # pilot behavior. Essential live readers never pass through this gate.
        return "write-cap"
    if snapshot.account_storage_upper + stored + storage_bytes > ACCOUNT_STORAGE_CAP:
        return "account-storage-cap"
    if snapshot.catalog_storage_upper + stored + storage_bytes > PILOT_STORAGE_CAP:
        return "catalog-storage-cap"
    return "allowed"


def init_ledger(conn):
    """Explicit isolated setup; not invoked by reserve."""
    conn.execute("""CREATE TABLE IF NOT EXISTS bob_d1_budget_reservations (
        reservation_id TEXT PRIMARY KEY,
        day_start TIMESTAMPTZ NOT NULL,
        reserved_at TIMESTAMPTZ NOT NULL,
        requests BIGINT NOT NULL CHECK(requests>0),
        rows_read BIGINT NOT NULL CHECK(rows_read>=0),
        rows_written BIGINT NOT NULL CHECK(rows_written>=0),
        storage_bytes BIGINT NOT NULL CHECK(storage_bytes>=0)
    )""")


def reserve(conn, snapshot, reservation_id, *, requests, rows_read,
            rows_written, storage_bytes):
    """Commit before external requests; ambiguous failures consume quota.

    The caller must never execute after a denial/exception and must honor
    the reserved operation and byte upper bounds. Provider reconciliation
    must be independently verified before enabling future billing periods.
    """
    if not getattr(conn, "autocommit", False) or conn.info.transaction_status != 0:
        return "dedicated-autocommit-connection-required"
    if not isinstance(reservation_id, str) or not re.fullmatch(
            r"[A-Za-z0-9_-]{1,96}", reservation_id):
        return "invalid-reservation-id"
    with conn.transaction():
        conn.execute("SET TRANSACTION ISOLATION LEVEL READ COMMITTED")
        conn.execute("SET LOCAL lock_timeout = '2s'")
        conn.execute("SET LOCAL statement_timeout = '5s'")
        conn.execute("SELECT pg_advisory_xact_lock(hashtextextended(%s, 0))", (LOCK_KEY,))
        now = conn.execute("SELECT clock_timestamp()").fetchone()[0]
        args = dict(requests=requests, rows_read=rows_read,
                    rows_written=rows_written, storage_bytes=storage_bytes)
        decision = admission(snapshot, now, **args)
        if decision != "allowed":
            return decision
        start = day_start(now)
        if conn.execute("""SELECT 1 FROM bob_d1_budget_reservations
                WHERE reservation_id=%s""", (reservation_id,)).fetchone():
            return "reservation-already-consumed"
        if conn.execute("""SELECT 1 FROM bob_d1_budget_reservations
                WHERE day_start<>%s LIMIT 1""", (start,)).fetchone():
            return "period-reconciliation-required"
        sums = conn.execute("""SELECT COALESCE(SUM(requests),0),
            COALESCE(SUM(rows_read),0), COALESCE(SUM(rows_written),0),
            COALESCE(SUM(storage_bytes),0) FROM bob_d1_budget_reservations""").fetchone()
        decision = admission(snapshot, now, reserved=tuple(map(int, sums)), **args)
        if decision != "allowed":
            return decision
        conn.execute("""INSERT INTO bob_d1_budget_reservations
            (reservation_id,day_start,reserved_at,requests,rows_read,rows_written,storage_bytes)
            VALUES (%s,%s,%s,%s,%s,%s,%s)""",
            (reservation_id,start,now,requests,rows_read,rows_written,storage_bytes))
    return "reserved"
