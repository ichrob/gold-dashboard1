"""Conservative account-wide Cloudflare Queues pilot budget.

Isolated prototype, not a deployed poller. A verified usage snapshot must
cover all queues, delayed metrics and other clients. Provider pricing charges
64,000-byte units, including message metadata. Keep extra lifecycle headroom
for expiry/retry; never assume a small message on a pull before reading it.
No automatic refunds, period rollover, provider calls or plan changes.
"""
import re
from dataclasses import dataclass
from datetime import datetime,timedelta,timezone

DAILY_CAP=9000
REQUEST_CAP=1000
MAX_AGE=timedelta(minutes=5)
ROLLOVER_GUARD=timedelta(minutes=2)
LOCK="bob_cloudflare_queue_budget_v1"


@dataclass(frozen=True)
class QueueBudget:
    observed_at: datetime
    day_start: datetime
    operations_upper: int
    requests_upper: int
    coverage_verified: bool=False
    free_plan_verified: bool=False
    consumer_configuration_verified: bool=False


def day_start(now):
    return now.astimezone(timezone.utc).replace(hour=0,minute=0,second=0,microsecond=0)


def charge(*,producer_operations=0,pull_operations=0,ack_operations=0,payload_bytes=0):
    values=(producer_operations,pull_operations,ack_operations,payload_bytes)
    if any(type(v) is not int or v<0 for v in values):
        raise ValueError("invalid-budget")
    if sum(values[:3])!=1:
        raise ValueError("one-operation-required")
    if producer_operations:
        if not 0<payload_bytes<=2048:
            raise ValueError("payload-size-unverified")
        # One small send plus lifecycle headroom for configured retry and
        # eventual deletion. Explicit pull and ack are charged separately.
        return 4
    if payload_bytes:
        raise ValueError("unexpected-payload-size")
    # Unknown delivery size up to provider limit, conservatively 3 units.
    return 3


def admission(snapshot,now,units,*,reserved=(0,0)):
    if not isinstance(snapshot,QueueBudget):
        return "usage-unavailable"
    if any(not isinstance(t,datetime) or t.utcoffset() is None
           for t in (now,snapshot.observed_at,snapshot.day_start)):
        return "invalid-clock"
    now=now.astimezone(timezone.utc)
    start=day_start(now)
    if snapshot.day_start!=start:
        return "billing-period-unverified"
    if not start<=snapshot.observed_at<=now or now-snapshot.observed_at>MAX_AGE:
        return "usage-stale-or-future"
    if now>=start+timedelta(days=1)-ROLLOVER_GUARD:
        return "rollover-guard"
    if not all(v is True for v in (snapshot.coverage_verified,
                                    snapshot.free_plan_verified,
                                    snapshot.consumer_configuration_verified)):
        return "coverage-unverified"
    if (not isinstance(reserved,tuple) or len(reserved)!=2 or
            any(type(v) is not int or v<0 for v in
                (units,snapshot.operations_upper,snapshot.requests_upper)+reserved)
            or units not in (3,4)):
        return "invalid-budget"
    if snapshot.operations_upper+reserved[0]+units>DAILY_CAP:
        return "operations-cap"
    if snapshot.requests_upper+reserved[1]+1>REQUEST_CAP:
        return "request-cap"
    return "allowed"


def init_ledger(conn):
    if not getattr(conn,"autocommit",False) or conn.info.transaction_status!=0:
        raise ValueError("dedicated-autocommit-connection-required")
    conn.execute("""CREATE TABLE IF NOT EXISTS bob_queue_budget_reservations_v1 (
        reservation_id TEXT PRIMARY KEY,
        day_start TIMESTAMPTZ NOT NULL,
        reserved_at TIMESTAMPTZ NOT NULL,
        operations BIGINT NOT NULL CHECK(operations IN (3,4))
    )""")


def reserve(conn,snapshot,reservation_id,**kwargs):
    """Commit the reservation before exactly one metered request."""
    if not getattr(conn,"autocommit",False) or conn.info.transaction_status!=0:
        return "dedicated-autocommit-connection-required"
    if not isinstance(reservation_id,str) or not re.fullmatch("[A-Za-z0-9_-]{1,96}",reservation_id):
        return "invalid-reservation-id"
    try:
        units=charge(**kwargs)
    except (TypeError,ValueError):
        return "invalid-budget"
    with conn.transaction():
        conn.execute("SET TRANSACTION ISOLATION LEVEL READ COMMITTED")
        conn.execute("SET LOCAL lock_timeout='2s'")
        conn.execute("SET LOCAL statement_timeout='5s'")
        conn.execute("SELECT pg_advisory_xact_lock(hashtextextended(%s,0))",(LOCK,))
        now=conn.execute("SELECT clock_timestamp()").fetchone()[0]
        decision=admission(snapshot,now,units)
        if decision!="allowed":
            return decision
        if conn.execute("""SELECT 1 FROM bob_queue_budget_reservations_v1
            WHERE reservation_id=%s""",(reservation_id,)).fetchone():
            return "reservation-already-consumed"
        start=day_start(now)
        if conn.execute("""SELECT 1 FROM bob_queue_budget_reservations_v1
            WHERE day_start<>%s LIMIT 1""",(start,)).fetchone():
            return "period-reconciliation-required"
        counts=conn.execute("""SELECT COALESCE(SUM(operations),0),COUNT(*)
            FROM bob_queue_budget_reservations_v1""").fetchone()
        decision=admission(snapshot,now,units,reserved=tuple(map(int,counts)))
        if decision!="allowed":
            return decision
        conn.execute("""INSERT INTO bob_queue_budget_reservations_v1
            (reservation_id,day_start,reserved_at,operations) VALUES (%s,%s,%s,%s)""",
            (reservation_id,start,now,units))
    return "reserved"
