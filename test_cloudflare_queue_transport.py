"""Synthetic-only queue transport and receipt tests; no Cloudflare requests."""
import hashlib
import json
import os
import secrets
import threading
import unittest
from concurrent.futures import ThreadPoolExecutor
from unittest.mock import MagicMock, patch

from cloudflare_queue_transport import QueueProducer, parse_hint, init_receipts, accept_verified_hint
from cloudflare_research_extension import job_message, catalog_record


def record():
    return catalog_record("research-summary", {"fixture":"synthetic"},
                          source_verified=True, external_scope_approved=True)


class TransportTests(unittest.TestCase):
    def setUp(self):
        self.record=record()
        self.payload=job_message(self.record[0],"research-refresh")
        self.client=QueueProducer("a"*32,"b"*32,"c"*32)

    def test_canonical_only(self):
        self.assertEqual(parse_hint(self.payload)[0],hashlib.sha256(self.payload).hexdigest())
        for invalid in (b"",b"{}",b" "+self.payload,self.payload+b" ",
                        self.payload.replace(b'"v":1',b'"v":true'),
                        b"x"*2049):
            with self.assertRaises(ValueError):
                parse_hint(invalid)

    def test_single_send_success(self):
        with patch("cloudflare_queue_transport.urllib.request.build_opener") as build:
            opener=build.return_value
            response=MagicMock()
            response.read.return_value=b'{"success":true,"errors":[],"result":null}'
            opener.open.return_value.__enter__.return_value=response
            self.assertTrue(self.client.send_once(self.payload))
            opener.open.assert_called_once()
            req=opener.open.call_args.args[0]
            self.assertEqual(req.full_url,"https://api.cloudflare.com/client/v4/accounts/"+("a"*32)+"/queues/"+("b"*32)+"/messages")
            self.assertEqual(json.loads(req.data),{"body":self.payload.decode("ascii"),"content_type":"text"})
            self.assertEqual(opener.open.call_args.kwargs["timeout"],15)

    def test_ambiguous_send_no_retry(self):
        with patch("cloudflare_queue_transport.urllib.request.build_opener") as build:
            build.return_value.open.side_effect=TimeoutError("fixture")
            self.assertFalse(self.client.send_once(self.payload))
            build.return_value.open.assert_called_once()

    def test_invalid_payload_never_sends(self):
        with patch("cloudflare_queue_transport.urllib.request.build_opener") as build:
            with self.assertRaises(ValueError):
                self.client.send_once(b'{"job_kind":"trade"}')
            build.assert_not_called()

    def test_bad_provider_id(self):
        with self.assertRaises(ValueError):
            QueueProducer("https://example.invalid","b"*32,"c"*32)


@unittest.skipUnless(os.environ.get("BOB_TEST_DATABASE_URL"),"CI PostgreSQL integration")
class ReceiptTests(unittest.TestCase):
    def setUp(self):
        import psycopg
        self.pg=psycopg
        self.dsn=os.environ["BOB_TEST_DATABASE_URL"]
        self.schema="hint_receipts_test_"+secrets.token_hex(8)
        with self.pg.connect(self.dsn,autocommit=True) as conn:
            conn.execute("CREATE SCHEMA "+self.schema)
        self.addCleanup(self.drop_schema)
        with self.connect() as conn:
            init_receipts(conn)
        self.record=record()
        self.payload=job_message(self.record[0],"research-refresh")

    def drop_schema(self):
        with self.pg.connect(self.dsn,autocommit=True) as conn:
            conn.execute("DROP SCHEMA "+self.schema+" CASCADE")

    def connect(self):
        conn=self.pg.connect(self.dsn,autocommit=True)
        conn.execute("SET search_path TO "+self.schema)
        return conn

    def accept(self, payload=None, catalog=None, **kwargs):
        with self.connect() as conn:
            return accept_verified_hint(conn,self.payload if payload is None else payload,
                                        self.record if catalog is None else catalog,
                                        **{"scope_approved":True,**kwargs})

    def test_receipt_durable_and_duplicate(self):
        a=self.accept()
        b=self.accept()
        self.assertTrue(a["persisted"])
        self.assertFalse(a["duplicate"])
        self.assertTrue(b["duplicate"])
        self.assertEqual(a["jobId"],b["jobId"])
        self.assertFalse(a["researchCompleted"])

    def test_scope_and_mismatch(self):
        with self.assertRaises(ValueError):
            self.accept(scope_approved=False)
        with self.assertRaises(ValueError):
            self.accept(payload=job_message("b"*64,"research-refresh"))
        altered=list(self.record)
        altered[4]='{"fixture":"changed"}'
        with self.assertRaises(ValueError):
            self.accept(catalog=altered)
        with self.connect() as conn:
            self.assertEqual(conn.execute("SELECT count(*) FROM bob_research_hint_receipts_v1").fetchone()[0],0)

    def test_concurrent_receipts(self):
        barrier=threading.Barrier(2)
        def run(_):
            barrier.wait(timeout=10)
            return self.accept()["duplicate"]
        with ThreadPoolExecutor(max_workers=2) as pool:
            self.assertCountEqual(list(pool.map(run,[1,2])),[True,False])
        with self.connect() as conn:
            self.assertEqual(conn.execute("SELECT count(*) FROM bob_research_hint_receipts_v1").fetchone()[0],1)


if __name__=="__main__":
    unittest.main()
