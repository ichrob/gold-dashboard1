"""Isolated PostgreSQL outbox tests; no external queue requests."""
import os
import secrets
import threading
import unittest
from concurrent.futures import ThreadPoolExecutor
from unittest.mock import Mock

from cloudflare_research_outbox import init_outbox, enqueue, dispatch_one, _claim


@unittest.skipUnless(os.environ.get("BOB_TEST_DATABASE_URL"), "CI PostgreSQL integration")
class OutboxTests(unittest.TestCase):
    def setUp(self):
        import psycopg
        self.pg=psycopg
        self.dsn=os.environ["BOB_TEST_DATABASE_URL"]
        self.schema="research_outbox_test_"+secrets.token_hex(8)
        with self.pg.connect(self.dsn,autocommit=True) as conn:
            conn.execute("CREATE SCHEMA "+self.schema)
        self.addCleanup(self.drop_schema)
        with self.connect() as conn:
            init_outbox(conn)
        self.reserve=Mock(return_value="reserved")
        self.send=Mock(return_value=True)

    def drop_schema(self):
        with self.pg.connect(self.dsn,autocommit=True) as conn:
            conn.execute("DROP SCHEMA "+self.schema+" CASCADE")

    def connect(self):
        conn=self.pg.connect(self.dsn,autocommit=True)
        conn.execute("SET search_path TO "+self.schema)
        return conn

    def add(self,record_id="a"*64,**kwargs):
        flags=dict(catalog_readback_verified=True,external_scope_approved=True)
        flags.update(kwargs)
        with self.connect() as conn:
            return enqueue(conn,record_id,"research-refresh",**flags)

    def dispatch(self,**kwargs):
        flags=dict(reserve=self.reserve,send_once=self.send,
                   provider_ready=True,free_plan_verified=True,
                   external_scope_approved=True)
        flags.update(kwargs)
        with self.connect() as conn:
            return dispatch_one(conn,**flags)

    def test_scope_and_duplicate_enqueue(self):
        with self.assertRaises(ValueError):
            self.add(external_scope_approved=False)
        self.assertEqual(self.add(),self.add())
        self.assertEqual(self.dispatch()["status"],"sent")
        self.assertEqual(self.dispatch()["status"],"empty")
        self.send.assert_called_once()
        self.reserve.assert_called_once()

    def test_provider_not_ready_leaves_job_ready(self):
        self.add()
        self.assertEqual(self.dispatch(provider_ready=False)["status"],"deferred")
        self.send.assert_not_called()
        self.assertEqual(self.dispatch()["status"],"sent")

    def test_denied_reservation(self):
        self.add()
        self.reserve.return_value="denied"
        self.assertEqual(self.dispatch()["status"],"denied")
        self.assertEqual(self.dispatch()["status"],"empty")
        self.send.assert_not_called()

    def test_send_uncertain_is_not_retried(self):
        self.add()
        self.send.side_effect=TimeoutError("fixture")
        self.assertEqual(self.dispatch()["status"],"unconfirmed")
        self.assertEqual(self.dispatch()["status"],"empty")
        self.send.assert_called_once()

    def test_crash_after_claim(self):
        self.add()
        with self.connect() as conn:
            self.assertIsNotNone(_claim(conn))
        self.assertEqual(self.dispatch()["status"],"empty")
        self.send.assert_not_called()

    def test_concurrent_dispatch_one_send(self):
        self.add()
        barrier=threading.Barrier(2)
        def run(_):
            barrier.wait(timeout=10)
            return self.dispatch()["status"]
        with ThreadPoolExecutor(max_workers=2) as pool:
            self.assertCountEqual(list(pool.map(run,[1,2])),["sent","empty"])
        self.send.assert_called_once()
        self.reserve.assert_called_once()


if __name__=="__main__":
    unittest.main()
