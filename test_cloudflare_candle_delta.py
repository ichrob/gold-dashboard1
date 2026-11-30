"""Offline transactional proof of the staged D1 contract using SQLite JSON1."""
import copy
import json
import sqlite3
import unittest

import cloudflare_candle_delta as d
from candle_reliability import SOURCES

KEY="biquote/1m"
NOW=1796000000
def candles(n=1201):
    start=(int(NOW)//60-n-2)*60000
    return [dict(openTime=start+i*60000,open=2000,high=2002,low=1999,
                 close=2001,isOpen=False,providerIsOpen=False,
                 instrument="XAU/USD",source=SOURCES["biquote"]) for i in range(n)]

class CandleD1DeltaTests(unittest.TestCase):
    def setUp(self):
        self.db=sqlite3.connect(":memory:")
        self.addCleanup(self.db.close)
        self.db.execute("PRAGMA foreign_keys=ON")
        for sql in d.SCHEMA:self.db.execute(sql)

    def apply(self,p):
        with self.db:
            return [self.db.execute(sql,args).fetchall()
                    for sql,args in p["batch"]]

    def read(self):
        return self.db.execute(d.READ,(KEY,)).fetchall()

    def count(self,table):
        self.assertIn(table,("bob_candle_d1_revision_v1","bob_candle_d1_current_v1"))
        return self.db.execute("SELECT count(*) FROM "+table).fetchone()[0]

    def test_bootstrap_roll_correction_and_stale_writer(self):
        bars=candles()
        old=bars[:-1]
        p=d.plan(KEY,[],old,0,now=NOW)
        self.assertEqual(p["changed"],1200)
        self.apply(p)
        self.assertTrue(d.check_readback(KEY,old,self.read(),now=NOW))
        self.assertEqual(self.count("bob_candle_d1_revision_v1"),1200)
        self.assertEqual(d.plan(KEY,old,copy.deepcopy(old),1,now=NOW)["batch"],[])
        new=bars[1:]
        p=d.plan(KEY,old,new,1,now=NOW)
        self.assertEqual((p["changed"],p["retired"]),(1,1))
        self.apply(p)
        self.assertTrue(d.check_readback(KEY,new,self.read(),now=NOW))
        self.assertEqual(self.count("bob_candle_d1_revision_v1"),1201)
        corrected=copy.deepcopy(new)
        corrected[-1]["high"]+=1
        q=d.plan(KEY,new,corrected,2,now=NOW)
        self.assertEqual((q["changed"],q["retired"]),(1,0))
        self.apply(q)
        self.assertTrue(d.check_readback(KEY,corrected,self.read(),now=NOW))
        self.assertEqual(self.count("bob_candle_d1_revision_v1"),1202)
        self.apply(p) # stale retry must not change current or evidence
        self.apply(q) # exact replay harmless
        self.assertTrue(d.check_readback(KEY,corrected,self.read(),now=NOW))
        self.assertEqual(self.count("bob_candle_d1_revision_v1"),1202)
        with self.assertRaises(ValueError):
            d.plan(KEY,corrected,old,3,now=NOW)
        with self.assertRaises(ValueError):
            d.plan(KEY,corrected,corrected[1:],3,now=NOW)

    def test_rest_string_bound_revision_parameters(self):
        bars = candles(4)
        def rest_apply(plan):
            with self.db:
                return [self.db.execute(sql, tuple(str(arg) for arg in args)).fetchall()
                        for sql, args in plan["batch"]]
        old = bars[:3]
        rest_apply(d.plan(KEY, [], old, 0, now=NOW))
        self.assertTrue(d.check_readback(KEY, old, self.read(), now=NOW))
        new = bars[1:]
        rest_apply(d.plan(KEY, old, new, 1, now=NOW))
        self.assertTrue(d.check_readback(KEY, new, self.read(), now=NOW))
        self.assertEqual(self.count("bob_candle_d1_revision_v1"), 4)

    def test_wrong_prior_digest_and_transaction_rollback(self):
        bars=candles(4)
        old=bars[:3]
        self.apply(d.plan(KEY,[],old,0,now=NOW))
        wrong=copy.deepcopy(old)
        wrong[0]["high"]+=1
        p=d.plan(KEY,wrong,bars,1,now=NOW)
        self.apply(p)
        self.assertTrue(d.check_readback(KEY,old,self.read(),now=NOW))
        p=d.plan(KEY,old,bars,1,now=NOW)
        with self.assertRaises(sqlite3.OperationalError):
            self.apply({**p,"batch":p["batch"][:2]+[("invalid sql",())]})
        self.assertTrue(d.check_readback(KEY,old,self.read(),now=NOW))
        self.assertEqual(self.count("bob_candle_d1_revision_v1"),3)
        self.apply(p)
        self.assertTrue(d.check_readback(KEY,bars,self.read(),now=NOW))
        self.assertEqual(self.count("bob_candle_d1_current_v1"),4)

    def test_provenance_and_missing_candle_remain_exact(self):
        bars=candles(4)
        gaps=[bars[0],bars[2],bars[3]]
        self.apply(d.plan(KEY,[],gaps,0,now=NOW))
        self.assertTrue(d.check_readback(KEY,gaps,self.read(),now=NOW))
        self.assertEqual(self.count("bob_candle_d1_current_v1"),3)
        invalid=copy.deepcopy(gaps)
        invalid[0]["estimated"]=True
        with self.assertRaises(ValueError):
            d.plan(KEY,gaps,invalid,1,now=NOW)
