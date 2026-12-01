"""Isolated PostgreSQL integration tests; no provider requests."""
import os
import secrets
import threading
import unittest
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta, timezone
from dataclasses import replace

from r2_archive_admission import R2Budget, STORAGE_CAP, CLASS_A_CAP
from r2_budget_ledger import init_ledger, reserve, _calendar_period


@unittest.skipUnless(os.environ.get("BOB_TEST_DATABASE_URL"), "CI PostgreSQL integration")
class R2LedgerTests(unittest.TestCase):
    def setUp(self):
        import psycopg
        self.pg = psycopg
        self.dsn = os.environ["BOB_TEST_DATABASE_URL"]
        self.schema = "r2_ledger_test_" + secrets.token_hex(8)
        with self.pg.connect(self.dsn, autocommit=True) as conn:
            conn.execute("CREATE SCHEMA " + self.schema)
        with self.connect() as conn:
            init_ledger(conn)
            now = conn.execute("SELECT clock_timestamp()").fetchone()[0].astimezone(timezone.utc)
        start, end = _calendar_period(now)
        self.budget = R2Budget(now, start, end, 0, 0, 0, True, True)

    def tearDown(self):
        with self.pg.connect(self.dsn, autocommit=True) as conn:
            conn.execute("DROP SCHEMA " + self.schema + " CASCADE")

    def connect(self):
        conn = self.pg.connect(self.dsn, autocommit=True)
        conn.execute("SET search_path TO " + self.schema)
        return conn

    def attempt(self, reservation_id, snapshot=None, **kwargs):
        with self.connect() as conn:
            return reserve(conn, self.budget if snapshot is None else snapshot,
                           reservation_id, **kwargs)

    def test_restart_duplicate_and_no_refund(self):
        self.assertEqual(self.attempt("first", added_bytes=STORAGE_CAP, class_a=1), "reserved")
        self.assertEqual(self.attempt("first", class_a=1), "reservation-already-consumed")
        self.assertEqual(self.attempt("second", added_bytes=1, class_a=1), "storage-cap")

    def test_simultaneous_reservations(self):
        barrier = threading.Barrier(2)
        def run(name):
            with self.connect() as conn:
                barrier.wait(timeout=10)
                return reserve(conn, self.budget, name, class_a=CLASS_A_CAP)
        with ThreadPoolExecutor(max_workers=2) as pool:
            results = list(pool.map(run, ["left", "right"]))
        self.assertCountEqual(results, ["reserved", "class-a-cap"])
        with self.connect() as conn:
            self.assertEqual(conn.execute("SELECT count(*) FROM bob_r2_budget_reservations").fetchone()[0], 1)

    def test_stale_or_unverified_usage(self):
        self.assertEqual(self.attempt("stale", replace(self.budget,
            observed_at=self.budget.observed_at-timedelta(minutes=6)), class_a=1),
            "usage-stale-or-period-unknown")
        self.assertEqual(self.attempt("unverified", replace(self.budget,
            coverage_verified=False), class_a=1), "account-coverage-unverified")

    def test_rollover_requires_reconciliation(self):
        with self.connect() as conn:
            conn.execute("""INSERT INTO bob_r2_budget_reservations
                (reservation_id, period_start, period_end, reserved_at, bytes, class_a, class_b)
                VALUES (%s,%s,%s,%s,1,1,0)""",
                ("prior", self.budget.period_start-timedelta(days=31),
                 self.budget.period_start, self.budget.period_start-timedelta(days=1)))
        self.assertEqual(self.attempt("new", class_a=1), "period-reconciliation-required")

    def test_external_transaction_and_no_operations(self):
        with self.connect() as conn:
            with conn.transaction():
                self.assertEqual(reserve(conn, self.budget, "nested", class_a=1),
                                 "dedicated-autocommit-connection-required")
        self.assertEqual(self.attempt("empty"), "no-operations-reserved")


if __name__ == "__main__":
    unittest.main()
