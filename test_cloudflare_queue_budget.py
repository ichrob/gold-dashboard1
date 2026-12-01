"""Offline and isolated PostgreSQL tests for queue reservation limits."""
import os
import secrets
import threading
import unittest
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from datetime import datetime,timedelta,timezone

from cloudflare_queue_budget import (
    QueueBudget,admission,charge,day_start,init_ledger,reserve,
    DAILY_CAP,REQUEST_CAP,
)


def fixture(now):
    return QueueBudget(now,day_start(now),0,0,True,True,True)


class QueueBudgetTests(unittest.TestCase):
    def setUp(self):
        self.now=datetime(2026,11,28,12,tzinfo=timezone.utc)
        self.snapshot=fixture(self.now)

    def test_conservative_metering(self):
        self.assertEqual(charge(producer_operations=1,payload_bytes=2048),4)
        self.assertEqual(charge(pull_operations=1),3)
        self.assertEqual(charge(ack_operations=1),3)
        for bad in ({},{'producer_operations':1,'payload_bytes':2049},
                    {'pull_operations':1,'payload_bytes':1},
                    {'pull_operations':1,'ack_operations':1},
                    {'pull_operations':True},{'ack_operations':-1}):
            with self.assertRaises(ValueError):
                charge(**bad)

    def test_caps(self):
        self.assertEqual(admission(self.snapshot,self.now,4),"allowed")
        self.assertEqual(admission(replace(self.snapshot,operations_upper=DAILY_CAP-3),
                                   self.now,4),"operations-cap")
        self.assertEqual(admission(self.snapshot,self.now,3,
                                   reserved=(0,REQUEST_CAP)),"request-cap")

    def test_no_guessed_usage(self):
        for flag in ("coverage_verified","free_plan_verified",
                     "consumer_configuration_verified"):
            self.assertEqual(admission(replace(self.snapshot,**{flag:False}),
                                       self.now,3),"coverage-unverified")
        self.assertEqual(admission(replace(self.snapshot,
            observed_at=self.now-timedelta(minutes=6)),self.now,3),"usage-stale-or-future")
        self.assertEqual(admission(replace(self.snapshot,
            observed_at=self.now+timedelta(seconds=1)),self.now,3),"usage-stale-or-future")
        self.assertEqual(admission(replace(self.snapshot,
            day_start=day_start(self.now)-timedelta(days=1)),self.now,3),"billing-period-unverified")
        end=self.now.replace(hour=23,minute=59)
        self.assertEqual(admission(fixture(end),end,3),"rollover-guard")

    def test_invalid_units_and_reservations(self):
        self.assertEqual(admission(self.snapshot,self.now,0),"invalid-budget")
        self.assertEqual(admission(self.snapshot,self.now,3,reserved=(-1,0)),"invalid-budget")


@unittest.skipUnless(os.environ.get("BOB_TEST_DATABASE_URL"),"CI PostgreSQL integration")
class DurableQueueBudgetTests(unittest.TestCase):
    def setUp(self):
        import psycopg
        self.pg=psycopg
        self.dsn=os.environ["BOB_TEST_DATABASE_URL"]
        self.schema="queue_budget_test_"+secrets.token_hex(8)
        with self.pg.connect(self.dsn,autocommit=True) as conn:
            conn.execute("CREATE SCHEMA "+self.schema)
        self.addCleanup(self.drop_schema)
        with self.connect() as conn:
            init_ledger(conn)
            now=conn.execute("SELECT clock_timestamp()").fetchone()[0]
        self.snapshot=fixture(now)
        if now.astimezone(timezone.utc)>=day_start(now)+timedelta(days=1,minutes=-2):
            self.skipTest("billing-day rollover guard")

    def drop_schema(self):
        with self.pg.connect(self.dsn,autocommit=True) as conn:
            conn.execute("DROP SCHEMA "+self.schema+" CASCADE")

    def connect(self):
        conn=self.pg.connect(self.dsn,autocommit=True)
        conn.execute("SET search_path TO "+self.schema)
        return conn

    def attempt(self,ident,snapshot=None):
        with self.connect() as conn:
            return reserve(conn,snapshot or self.snapshot,ident,pull_operations=1)

    def test_no_reuse_across_connections(self):
        self.assertEqual(self.attempt("once"),"reserved")
        self.assertEqual(self.attempt("once"),"reservation-already-consumed")

    def test_concurrent_last_budget(self):
        snapshot=replace(self.snapshot,operations_upper=DAILY_CAP-3)
        barrier=threading.Barrier(2)
        def run(name):
            barrier.wait(timeout=10)
            return self.attempt(name,snapshot)
        with ThreadPoolExecutor(max_workers=2) as pool:
            self.assertCountEqual(list(pool.map(run,["a","b"])),["reserved","operations-cap"])

    def test_previous_day_and_nested_transaction(self):
        with self.connect() as conn:
            with conn.transaction():
                self.assertEqual(reserve(conn,self.snapshot,"nested",ack_operations=1),
                                 "dedicated-autocommit-connection-required")
            start=self.snapshot.day_start-timedelta(days=1)
            conn.execute("""INSERT INTO bob_queue_budget_reservations_v1
                (reservation_id,day_start,reserved_at,operations) VALUES (%s,%s,%s,3)""",
                ("prior",start,start))
        self.assertEqual(self.attempt("next"),"period-reconciliation-required")


if __name__=="__main__":
    unittest.main()
