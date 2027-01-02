"""Offline and isolated PostgreSQL quota tests; no provider requests."""
import os
import secrets
import threading
import unittest
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from datetime import datetime, timedelta, timezone

from cloudflare_d1_budget import (
    D1Budget, admission, day_start, init_ledger, reserve,
    REQUEST_CAP, READ_CAP, WRITE_CAP, PILOT_STORAGE_CAP, ACCOUNT_STORAGE_CAP,
)


def fixture(now):
    return D1Budget(now, day_start(now), 0, 0, 0, 0, 0, True, True, True, 2000)


class AdmissionTests(unittest.TestCase):
    def setUp(self):
        self.now = datetime(2026, 11, 28, 12, tzinfo=timezone.utc)
        self.snapshot = fixture(self.now)

    def check(self, snapshot=None, **kwargs):
        args = dict(requests=2, rows_read=8, rows_written=8, storage_bytes=65536)
        args.update(kwargs)
        return admission(snapshot if snapshot is not None else self.snapshot, self.now, **args)

    def test_admission_and_caps(self):
        self.assertEqual(self.check(), "allowed")
        for field, cap, reason in (
            ("requests", REQUEST_CAP, "request-cap"),
            ("rows_read", READ_CAP, "read-cap"),
            ("rows_written", WRITE_CAP, "write-cap"),
            ("storage_bytes", PILOT_STORAGE_CAP, "catalog-storage-cap"),
        ):
            self.assertEqual(self.check(**{field: cap + 1}), reason)
        self.assertEqual(self.check(replace(self.snapshot,
            account_storage_upper=ACCOUNT_STORAGE_CAP)), "account-storage-cap")
        self.assertEqual(self.check(reserved=(REQUEST_CAP, 0, 0, 0)), "request-cap")

    def test_operational_cap_and_protected_future_writes(self):
        self.assertEqual(WRITE_CAP, 58_000)
        for reserve in (1, 2000, 10000):
            snap=replace(self.snapshot, essential_future_writes_upper=reserve,
                         rows_written_upper=WRITE_CAP-reserve-8)
            self.assertEqual(self.check(snap), "allowed")
            self.assertEqual(self.check(snap,rows_written=9), "write-cap")
            self.assertEqual(self.check(snap,reserved=(0,0,1,0)), "write-cap")
        for unknown in (None, 0, -1, True, 1.5, WRITE_CAP+1):
            self.assertEqual(self.check(replace(self.snapshot,
                essential_future_writes_upper=unknown)), "essential-write-reserve-unverified")
        # Known spent writes alone may exhaust the goal; read-only pilot
        # checks do not need a guessed future write allowance.
        snap=replace(self.snapshot, rows_written_upper=WRITE_CAP,
                     essential_future_writes_upper=None)
        self.assertEqual(self.check(snap,rows_written=0,storage_bytes=0), "allowed")
        self.assertEqual(self.check(replace(snap,rows_written_upper=WRITE_CAP+1),
            rows_written=0,storage_bytes=0), "write-cap")

    def test_unknown_stale_and_period(self):
        self.assertEqual(self.check(replace(self.snapshot, coverage_verified=False)), "coverage-unverified")
        self.assertEqual(self.check(replace(self.snapshot, free_plan_verified=False)), "coverage-unverified")
        self.assertEqual(self.check(replace(self.snapshot, catalog_schema_verified=False)), "coverage-unverified")
        self.assertEqual(self.check(replace(self.snapshot,
            observed_at=self.now-timedelta(minutes=6))), "usage-stale-or-future")
        self.assertEqual(self.check(replace(self.snapshot,
            day_start=day_start(self.now)-timedelta(days=1))), "billing-period-unverified")
        self.assertEqual(self.check(replace(self.snapshot,
            observed_at=self.now+timedelta(seconds=1))), "usage-stale-or-future")

    def test_invalid_and_rollover(self):
        self.assertEqual(self.check(requests=True), "invalid-budget")
        self.assertEqual(self.check(rows_read=-1), "invalid-budget")
        self.assertEqual(self.check(requests=0), "invalid-reservation")
        self.assertEqual(self.check(rows_written=0), "invalid-reservation")
        self.assertEqual(self.check(reserved=(0, 0, -1, 0)), "invalid-budget")
        self.now = self.now.replace(hour=23, minute=59)
        self.assertEqual(self.check(fixture(self.now)), "rollover-guard")


@unittest.skipUnless(os.environ.get("BOB_TEST_DATABASE_URL"), "CI PostgreSQL integration")
class DurableTests(unittest.TestCase):
    def setUp(self):
        import psycopg
        self.pg = psycopg
        self.dsn = os.environ["BOB_TEST_DATABASE_URL"]
        self.schema = "d1_budget_test_" + secrets.token_hex(8)
        with self.pg.connect(self.dsn, autocommit=True) as conn:
            conn.execute("CREATE SCHEMA " + self.schema)
        with self.connect() as conn:
            init_ledger(conn)
            now = conn.execute("SELECT clock_timestamp()").fetchone()[0]
        self.snapshot = fixture(now)
        if now.astimezone(timezone.utc) >= day_start(now)+timedelta(days=1, minutes=-2):
            self.skipTest("billing-day rollover guard")

    def tearDown(self):
        with self.pg.connect(self.dsn, autocommit=True) as conn:
            conn.execute("DROP SCHEMA " + self.schema + " CASCADE")

    def connect(self):
        conn = self.pg.connect(self.dsn, autocommit=True)
        conn.execute("SET search_path TO " + self.schema)
        return conn

    def attempt(self, name, **kwargs):
        args = dict(requests=2, rows_read=8, rows_written=8, storage_bytes=65536)
        args.update(kwargs)
        with self.connect() as conn:
            return reserve(conn, self.snapshot, name, **args)

    def test_restart_consumes_reservation(self):
        self.assertEqual(self.attempt("once"), "reserved")
        self.assertEqual(self.attempt("once"), "reservation-already-consumed")

    def test_concurrent_reservations(self):
        barrier = threading.Barrier(2)
        def run(name):
            barrier.wait(timeout=10)
            return self.attempt(name, requests=REQUEST_CAP)
        with ThreadPoolExecutor(max_workers=2) as pool:
            self.assertCountEqual(list(pool.map(run, ["a", "b"])), ["reserved", "request-cap"])
        with self.connect() as conn:
            self.assertEqual(conn.execute("SELECT count(*) FROM bob_d1_budget_reservations").fetchone()[0], 1)

    def test_day_change_and_nested_transaction(self):
        with self.connect() as conn:
            with conn.transaction():
                self.assertEqual(reserve(conn, self.snapshot, "nested", requests=2,
                    rows_read=8, rows_written=8, storage_bytes=65536),
                    "dedicated-autocommit-connection-required")
            start = self.snapshot.day_start - timedelta(days=1)
            conn.execute("""INSERT INTO bob_d1_budget_reservations
                (reservation_id,day_start,reserved_at,requests,rows_read,rows_written,storage_bytes)
                VALUES (%s,%s,%s,1,1,1,1)""", ("prior", start, start))
        self.assertEqual(self.attempt("next"), "period-reconciliation-required")


if __name__ == "__main__":
    unittest.main()
