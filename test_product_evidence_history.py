import copy
import json
import unittest
from unittest.mock import patch
import io
import sys
from types import SimpleNamespace
import product_evidence_history as m

# Synthetic identifier and synthetic prices. Never include the owner's data.
ISIN="DE0000000017"

def fixture():
    v={"isin":ISIN,"issuer":"BNP Paribas","venueDisplayed":"BNP OTC",
       "direction":"SHORT","currency":"EUR","underlying":"Gold","tradeApproved":False,
       "brokerScreenEvidence":{"source":"Vom Nutzer bereitgestellte DEGIRO-Produktbilder",
           "bid":1.01,"ask":1.02,"last":1.01,"quoteDisplayTimeOriginal":"01/01/2025 12:00",
           "displayTimezone":None,"termTimeOriginal":None,"koDisplayed":100,
           "strikeDisplayed":100,"ratioDenominatorDisplayed":10}}
    return {"schema":m.SCHEMA,"products":[v],"researchOnly":True,"tradeApproved":False}

FEED={"listOrigin":"degiro-screenshot","listUploadedAt":"2025-01-01T08:00:00Z",
      "products":[{"isin":ISIN,"direction":"SHORT"}]}

class FakeDB:
    def __init__(self):
        self.store={}; self.feed=FEED; self.writes=0
    def execute(self,sql,args=()):
        if "SELECT payload FROM bob_paper_products" in sql:
            result=(self.feed,)
        elif "INSERT INTO bob_product_evidence_history" in sql:
            self.writes+=1
            self.store.setdefault(args[0],json.loads(args[1]));result=None
        elif "SELECT payload FROM bob_product_evidence_history" in sql:
            result=(self.store[args[0]],) if args[0] in self.store else None
        else:
            raise AssertionError(sql)
        return SimpleNamespace(fetchone=lambda:result)

class HistoryTests(unittest.TestCase):
    def test_realistic_archive(self):
        digest,record=m.normalize(fixture(),FEED)
        self.assertEqual(len(digest),64)
        self.assertTrue(record["historyOnly"])
        self.assertFalse(record["tradeApproved"])
        self.assertFalse(record["products"][0]["executionConfirmed"])
        self.assertEqual(record["products"][0]["brokerScreenEvidence"]["quoteDisplayTimeOriginal"],"01/01/2025 12:00")
        self.assertIsNone(record["products"][0]["brokerScreenEvidence"]["displayTimezone"])
    def test_preserve_known_product_type(self):
        d=fixture();d["products"][0]["productTypeShown"]="Unlimited Short"
        _,r=m.normalize(d,FEED)
        self.assertEqual(r["products"][0]["productTypeShown"],"Unlimited Short")
        d["products"][0]["productTypeShown"]="Unknown personal annotation"
        with self.assertRaises(ValueError):m.normalize(d,FEED)
    def test_partial_quote_no_invention(self):
        d=fixture();s=d["products"][0]["brokerScreenEvidence"]
        s.update(bid=None,ask=None,quoteDisplayTimeOriginal=None)
        _,r=m.normalize(d,FEED)
        self.assertIsNone(r["products"][0]["brokerScreenEvidence"]["bid"])
        self.assertIsNone(r["products"][0]["brokerScreenEvidence"]["quoteDisplayTimeOriginal"])
    def test_reject_unknown_sensitive_fields(self):
        for key in ("accountBalance","password","tradeApproved"):
            d=fixture()
            d["products"][0]["brokerScreenEvidence"][key]=123
            with self.assertRaises(ValueError):m.normalize(d,FEED)
    def test_reject_wrong_product_or_bad_list(self):
        d=fixture();d["products"][0]["isin"]="DE0000000018"
        with self.assertRaises(ValueError):m.normalize(d,FEED)
        with self.assertRaises(ValueError):m.normalize(fixture(),{"products":[]})
    def test_reject_reversed_spread(self):
        d=fixture();d["products"][0]["brokerScreenEvidence"]["bid"]=2
        with self.assertRaises(ValueError):m.normalize(d,FEED)
    def test_reject_trade_approval(self):
        d=fixture();d["products"][0]["tradeApproved"]=True
        with self.assertRaises(ValueError):m.normalize(d,FEED)
    def test_reject_invented_timezone(self):
        d=fixture();d["products"][0]["brokerScreenEvidence"]["displayTimezone"]="Europe/Zurich"
        with self.assertRaises(ValueError):m.normalize(d,FEED)
    def test_reject_bad_numbers_and_invalid_date(self):
        for v in (float("nan"),float("inf"),True,0,-1,"1.02"):
            d=fixture();d["products"][0]["brokerScreenEvidence"]["bid"]=v
            with self.assertRaises(ValueError):m.normalize(d,FEED)
        d=fixture();d["products"][0]["brokerScreenEvidence"]["quoteDisplayTimeOriginal"]="31/02/2025 12:00"
        with self.assertRaises(ValueError):m.normalize(d,FEED)
    def test_reject_issuer_url_wrong_contract(self):
        d=fixture();d["products"][0]["historicalPublicIssuerEvidence"]={"url":"https://example.invalid/"+ISIN,"source":"Suchindex-Auszug der Originalproduktseite","liveVerification":False}
        with self.assertRaises(ValueError):m.normalize(d,FEED)
    def test_save_read_dedupe_isolated(self):
        db=FakeDB();d=fixture()
        result=m.handle(db,{"action":"save","document":d})
        self.assertTrue(result["saved"]);self.assertFalse(result["tradeApproved"])
        other=m.handle(db,{"action":"save","document":d})
        self.assertEqual(result["digest"],other["digest"])
        self.assertEqual(len(db.store),1)
        read=m.handle(db,{"action":"read","digest":result["digest"]})
        self.assertTrue(read["found"])
        self.assertEqual(read["record"],db.store[result["digest"]])
        self.assertFalse(m.handle(db,{"action":"read","digest":"f"*64})["found"])
    def test_auth_and_no_polling(self):
        h=SimpleNamespace(authenticated=lambda:False)
        sends=[]
        with patch.dict(sys.modules,{"bob_auth":SimpleNamespace(send=lambda *a,**k:sends.append((a,k)))}):
            self.assertTrue(m.serve(h,"/produktnachweise"))
        self.assertEqual(sends[0][0][1],303)
        self.assertEqual(sends[0][1]["location"],"/login?view=product-evidence-history")
        self.assertNotIn("setInterval",m.SCRIPT)
        self.assertIn("credentials:'same-origin'",m.SCRIPT)
        self.assertFalse(m.serve(h,"/other"))
    def test_safe_login_return(self):
        import importlib.util
        spec=importlib.util.spec_from_file_location("auth_history_test","bob_auth.py")
        auth=importlib.util.module_from_spec(spec)
        with patch.dict(sys.modules,{"bob_recovery":SimpleNamespace(),"bob_oauth":SimpleNamespace(resume_location=lambda h:"/")}):
            spec.loader.exec_module(auth)
            self.assertEqual(auth.login_destination({},"product-evidence-history"),"/produktnachweise")
            self.assertEqual(auth.login_destination({},"https://example.invalid"),"/")
    def test_exact_original_issuer_time(self):
        d=fixture();d["products"][0]["historicalPublicIssuerEvidence"]={
          "url":"https://derivate.bnpparibas.com/product-details/"+ISIN+"/",
          "source":"Suchindex-Auszug der Originalproduktseite","liveVerification":False,
          "displayDateTimeOriginal":"01.01.2025 12:00:01","bid":1,"ask":2,"ratio":0.1}
        _,r=m.normalize(d,FEED)
        self.assertEqual(r["products"][0]["historicalPublicIssuerEvidence"]["displayDateTimeOriginal"],"01.01.2025 12:00:01")
        self.assertFalse(r["products"][0]["historicalPublicIssuerEvidence"]["liveVerification"])

class HistoryDatabaseTests(unittest.TestCase):
    def test_postgres_roundtrip_and_isolation(self):
        import os
        import uuid
        url=os.environ.get("BOB_TEST_DATABASE_URL")
        if not url:self.skipTest("CI PostgreSQL not configured")
        import psycopg
        with psycopg.connect(url) as conn:
            try:
                schema="history_evidence_"+uuid.uuid4().hex
                conn.execute("CREATE SCHEMA "+schema)
                conn.execute("SET LOCAL search_path TO "+schema)
                m.init(conn)
                conn.execute("CREATE TABLE bob_paper_products(id INT PRIMARY KEY,payload JSONB)")
                conn.execute("INSERT INTO bob_paper_products VALUES (1,%s::jsonb)",(json.dumps(FEED),))
                d=fixture()
                first=m.handle(conn,{"action":"save","document":d})
                second=m.handle(conn,{"action":"save","document":d})
                self.assertEqual(first["digest"],second["digest"])
                self.assertEqual(conn.execute("SELECT count(*) FROM bob_product_evidence_history_v1").fetchone()[0],1)
                found=m.handle(conn,{"action":"read","digest":first["digest"]})
                self.assertTrue(found["found"])
                self.assertFalse(found["record"]["tradeApproved"])
                self.assertEqual(conn.execute("SELECT payload FROM bob_paper_products").fetchone()[0],FEED)
            finally:
                conn.rollback()

if __name__=="__main__":unittest.main()
