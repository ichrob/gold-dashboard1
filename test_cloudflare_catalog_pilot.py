"""Test the composed pilot with isolated DB and simulated Cloudflare transports."""
import os
import secrets
import unittest
from datetime import timezone,timedelta
from unittest.mock import Mock,patch

from cloudflare_catalog_pilot import CatalogPilot,STORAGE_FLOOR
from cloudflare_d1_budget import D1Budget,day_start,init_ledger as init_d1
from cloudflare_queue_budget import QueueBudget,init_ledger as init_queue
from cloudflare_research_outbox import init_outbox
from cloudflare_queue_transport import init_receipts,parse_hint
from cloudflare_catalog_consumer import init_consumer
from cloudflare_queue_receiver import Delivery
from cloudflare_research_extension import CATALOG_INSERT,CATALOG_GET


class BindingTests(unittest.TestCase):
    def pilot(self,**overrides):
        defaults=dict(d1_snapshot=object(),queue_snapshot=object(),query=Mock(),
            producer=Mock(),receiver=Mock(),resource_identity_verified=True,
            scope_approved=True,accounting_verified=True)
        defaults.update(overrides)
        return CatalogPilot(Mock(),**defaults)

    def test_missing_evidence_defers_all_operations(self):
        for key in ("resource_identity_verified","scope_approved","accounting_verified"):
            p=self.pilot(**{key:False})
            self.assertEqual(p.stage("research-summary",{},"id")["status"],"deferred")
            self.assertEqual(p.dispatch()["status"],"deferred")
            self.assertEqual(p.consume("id")["status"],"deferred")
            p.query.assert_not_called()
            p.producer.send_once.assert_not_called()
            p.receiver.pull_once.assert_not_called()

    def test_reservation_routing_and_storage_headroom(self):
        p=self.pilot()
        with patch("cloudflare_catalog_pilot.reserve_d1",return_value="reserved") as d,patch(
             "cloudflare_catalog_pilot.reserve_queue",return_value="reserved") as q:
            self.assertEqual(p._reserve("r",catalog_read_operations=1),"reserved")
            d.assert_called_once_with(p.conn,p.d1_snapshot,"r",requests=1,rows_read=8,
                                      rows_written=0,storage_bytes=0)
            self.assertEqual(p._reserve("w",requests=2,rows_read=8,rows_written=8,storage_bytes=1234),"reserved")
            self.assertEqual(d.call_args.kwargs["storage_bytes"],STORAGE_FLOOR)
            self.assertEqual(p._reserve("p",pull_operations=1),"reserved")
            q.assert_called_once_with(p.conn,p.queue_snapshot,"p",pull_operations=1)
            self.assertEqual(p._reserve("bad",pull_operations=1,catalog_read_operations=1),"invalid-budget")
            self.assertEqual(p._reserve("bad",catalog_read_operations=True),"invalid-budget")
            self.assertEqual(d.call_count,2)
            self.assertEqual(q.call_count,1)

    def test_read_rejects_extra_records_and_fields(self):
        p=self.pilot()
        p.query.return_value={"success":True,"results":[{},{}]}
        with self.assertRaises(ValueError):
            p._read_catalog("a"*64)
        p.query.return_value={"success":True,"results":[{"extra":"field"}]}
        with self.assertRaises(ValueError):
            p._read_catalog("a"*64)


@unittest.skipUnless(os.environ.get("BOB_TEST_DATABASE_URL"),"isolated PostgreSQL integration")
class PilotIntegrationTests(unittest.TestCase):
    def setUp(self):
        import psycopg
        self.pg=psycopg
        self.dsn=os.environ["BOB_TEST_DATABASE_URL"]
        self.schema="catalog_pilot_test_"+secrets.token_hex(8)
        with self.pg.connect(self.dsn,autocommit=True) as c:
            c.execute("CREATE SCHEMA "+self.schema)
        self.addCleanup(self.cleanup_schema)
        self.conn=self.pg.connect(self.dsn,autocommit=True)
        self.addCleanup(self.conn.close)
        self.conn.execute("SET search_path TO "+self.schema)
        for init in (init_d1,init_queue,init_outbox,init_receipts,init_consumer):
            init(self.conn)
        now=self.conn.execute("SELECT clock_timestamp()").fetchone()[0]
        start=day_start(now)
        if now.astimezone(timezone.utc)>=start+timedelta(days=1,minutes=-2):
            self.skipTest("period rollover guard")
        self.d1=D1Budget(now,start,0,0,0,0,0,True,True,True,2000)
        self.queue=QueueBudget(now,start,0,0,True,True,True)
        self.records={}
        self.messages=[]
        self.acks=[]
        self.query=Mock(side_effect=self.query_fixture)
        self.producer=Mock()
        self.producer.send_once.side_effect=self.send_fixture
        self.receiver=Mock()
        self.receiver.pull_once.side_effect=self.pull_fixture
        self.receiver.ack_once.side_effect=self.ack_fixture

    def cleanup_schema(self):
        with self.pg.connect(self.dsn,autocommit=True) as c:
            c.execute("DROP SCHEMA "+self.schema+" CASCADE")

    def query_fixture(self,sql,params):
        if sql==CATALOG_INSERT:
            self.records[params[0]]=dict(zip(("kind","schema_version","content_sha256","summary_json"),params[1:]))
            return {"success":True}
        if sql==CATALOG_GET:
            row=self.records.get(params[0])
            return {"success":True,"results":[row] if row is not None else []}
        raise AssertionError("unexpected SQL")

    def send_fixture(self,payload):
        self.messages.append(payload)
        return True

    def pull_fixture(self):
        if not self.messages:
            return None
        payload=self.messages.pop(0)
        return Delivery(payload,"synthetic-lease",parse_hint(payload)[0])

    def ack_fixture(self,delivery):
        self.acks.append(delivery.job_id)
        return True

    def test_composed_cycle_and_actual_reservations(self):
        p=CatalogPilot(self.conn,d1_snapshot=self.d1,queue_snapshot=self.queue,
             query=self.query,producer=self.producer,receiver=self.receiver,
             resource_identity_verified=True,scope_approved=True,accounting_verified=True)
        staged=p.stage("research-summary",{"fixture":"synthetic"},"stage-1",source_verified=True)
        self.assertEqual(staged["status"],"staged")
        self.assertFalse(staged["deletionPermitted"])
        self.assertEqual(p.dispatch()["status"],"sent")
        result=p.consume("consume-1")
        self.assertEqual(result["status"],"acked")
        self.assertFalse(result["researchCompleted"])
        self.assertEqual(self.acks,[staged["jobId"]])
        self.assertEqual(self.query.call_count,3)
        self.assertEqual(self.conn.execute("SELECT count(*) FROM bob_d1_budget_reservations").fetchone()[0],2)
        self.assertEqual(self.conn.execute("SELECT sum(storage_bytes) FROM bob_d1_budget_reservations").fetchone()[0],STORAGE_FLOOR)
        self.assertEqual(self.conn.execute("SELECT count(*),sum(operations) FROM bob_queue_budget_reservations_v1").fetchone(),(3,10))
        self.assertEqual(p.consume("consume-1")["status"],"pull-budget-denied")
        self.receiver.pull_once.assert_called_once()


if __name__=="__main__":
    unittest.main()
