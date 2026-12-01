"""End-to-end isolated catalog queue pipeline with fake provider transport."""
import os
import secrets
import threading
import unittest
from concurrent.futures import ThreadPoolExecutor
from unittest.mock import Mock

from cloudflare_research_extension import catalog_record,job_message
from cloudflare_research_outbox import init_outbox,enqueue,dispatch_one
from cloudflare_queue_transport import init_receipts
from cloudflare_catalog_consumer import init_consumer,process_catalog_refresh,acknowledge_completed


@unittest.skipUnless(os.environ.get("BOB_TEST_DATABASE_URL"),"CI PostgreSQL integration")
class CatalogPipelineTests(unittest.TestCase):
    def setUp(self):
        import psycopg
        self.pg=psycopg
        self.dsn=os.environ["BOB_TEST_DATABASE_URL"]
        self.schema="catalog_pipeline_test_"+secrets.token_hex(8)
        with self.pg.connect(self.dsn,autocommit=True) as conn:
            conn.execute("CREATE SCHEMA "+self.schema)
        self.addCleanup(self.drop_schema)
        with self.connect() as conn:
            init_outbox(conn)
            init_receipts(conn)
            init_consumer(conn)
        self.record=catalog_record("research-summary",{"fixture":"synthetic","count":3},
                                   source_verified=True,external_scope_approved=True)
        self.payload=job_message(self.record[0],"catalog-refresh")
        self.reserve=Mock(return_value="reserved")
        self.send=Mock(return_value=True)
        self.ack=Mock(return_value=True)

    def drop_schema(self):
        with self.pg.connect(self.dsn,autocommit=True) as conn:
            conn.execute("DROP SCHEMA "+self.schema+" CASCADE")

    def connect(self):
        conn=self.pg.connect(self.dsn,autocommit=True)
        conn.execute("SET search_path TO "+self.schema)
        return conn

    def dispatch(self):
        with self.connect() as conn:
            job=enqueue(conn,self.record[0],"catalog-refresh",
                        catalog_readback_verified=True,external_scope_approved=True)
            result=dispatch_one(conn,reserve=self.reserve,send_once=self.send,
                                provider_ready=True,free_plan_verified=True,
                                external_scope_approved=True)
        self.assertEqual(result["status"],"sent")
        self.send.assert_called_once_with(self.payload)
        return job

    def process(self):
        with self.connect() as conn:
            return process_catalog_refresh(conn,self.payload,self.record,scope_approved=True)

    def acknowledge(self,job,lease="synthetic-lease",**kwargs):
        args=dict(reserve=self.reserve,ack_once=self.ack,provider_ready=True,
                  free_plan_verified=True,lease_binding_verified=True)
        args.update(kwargs)
        with self.connect() as conn:
            return acknowledge_completed(conn,job,lease,**args)

    def test_full_pipeline_and_restart(self):
        job=self.dispatch()
        self.assertEqual(self.acknowledge(job),"result-unavailable")
        self.ack.assert_not_called()
        first=self.process()
        again=self.process()
        self.assertTrue(first["catalogCompleted"])
        self.assertFalse(first["researchCompleted"])
        self.assertFalse(first["duplicate"])
        self.assertTrue(again["duplicate"])
        self.assertEqual(first["resultSha256"],again["resultSha256"])
        self.assertEqual(self.acknowledge(job),"acked")
        self.assertEqual(self.acknowledge(job),"lease-already-claimed")
        self.ack.assert_called_once_with("synthetic-lease")
        with self.connect() as conn:
            self.assertEqual(conn.execute("SELECT count(*) FROM bob_catalog_job_results_v1").fetchone()[0],1)
            self.assertEqual(conn.execute("SELECT count(*) FROM bob_catalog_ack_attempts_v1").fetchone()[0],1)

    def test_untrusted_origin_and_unsupported_work(self):
        with self.assertRaisesRegex(ValueError,"origin-job-unverified"):
            self.process()
        with self.connect() as conn:
            hint=job_message(self.record[0],"research-refresh")
            self.assertEqual(process_catalog_refresh(conn,hint,self.record,
                scope_approved=True)["status"],"handler-unavailable")
            self.assertEqual(conn.execute("SELECT count(*) FROM bob_catalog_job_results_v1").fetchone()[0],0)

    def test_concurrent_result(self):
        self.dispatch()
        barrier=threading.Barrier(2)
        def run(_):
            barrier.wait(timeout=10)
            return self.process()["duplicate"]
        with ThreadPoolExecutor(max_workers=2) as pool:
            self.assertCountEqual(list(pool.map(run,[1,2])),[True,False])

    def test_ambiguous_ack_not_retried(self):
        job=self.dispatch()
        self.process()
        self.ack.side_effect=TimeoutError("fixture")
        self.assertEqual(self.acknowledge(job),"unconfirmed")
        self.assertEqual(self.acknowledge(job),"lease-already-claimed")
        self.ack.assert_called_once()

    def test_budget_denied_and_lease_unverified(self):
        job=self.dispatch()
        self.process()
        self.assertEqual(self.acknowledge(job,lease_binding_verified=False),"deferred")
        self.reserve.return_value="denied"
        self.assertEqual(self.acknowledge(job),"denied")
        self.ack.assert_not_called()

    def test_corrupt_result_not_acked(self):
        job=self.dispatch()
        self.process()
        with self.connect() as conn:
            conn.execute("UPDATE bob_catalog_job_results_v1 SET result_json='{}' WHERE job_id=%s",(job,))
        self.assertEqual(self.acknowledge(job),"result-corrupt")
        self.ack.assert_not_called()


if __name__=="__main__":
    unittest.main()
