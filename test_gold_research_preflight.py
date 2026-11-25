import unittest
from contextlib import nullcontext
from types import SimpleNamespace
from psycopg.pq import TransactionStatus
from datetime import datetime, timezone
from contextlib import contextmanager
from unittest.mock import patch
import gold_research_preflight as p


def session(n=660):
    start=int(datetime(2026,11,25,7,tzinfo=timezone.utc).timestamp()*1000)
    return [dict(openTime=start+i*60000,open=2000,high=2001,low=1999,
                 close=2000,source="fixture",instrument="XAU/USD",isOpen=False)
            for i in range(n)]


class PreflightTest(unittest.TestCase):
    def test_headroom(self):
        self.assertTrue(p.headroom(dict(containerMiB=200,limitMiB=512))["allowed"])
        for sample in ({},{'containerMiB':380,'limitMiB':512},
                       {'containerMiB':90,'limitMiB':200},
                       {'containerMiB':-1,'limitMiB':512}):
            self.assertFalse(p.headroom(sample)["allowed"])

    def test_session_coverage(self):
        raw=session()
        result=p.coverage(raw)
        self.assertEqual(result["completeSessions"],1)
        self.assertEqual(result["longestContiguousBars"],660)
        self.assertFalse(result["enoughForInitialMatrix"])
        result=p.coverage(raw[:300]+raw[301:])
        self.assertEqual(result["completeSessions"],0)
        self.assertEqual(result["longestContiguousBars"],359)

    def test_no_db_under_pressure(self):
        with patch.object(p,"headroom",return_value={"allowed":False}):
            self.assertEqual(p.probe(None)["status"],"deferred_memory")

    def test_default_probe_never_calculates(self):
        @contextmanager
        def db():
            yield None
        with patch.object(p,"headroom",return_value={"allowed":True}), patch.object(
                p,"read_clocks",return_value=([b["openTime"] for b in session()],{"sourceKey":"biquote/1m",
                    "ambiguousClocks":0})), patch.object(p.center,"run") as calc:
            result=p.probe(db)
        calc.assert_not_called()
        self.assertEqual(result["status"],"clock_coverage_only")
        self.assertIsNone(result["coverage"]["enoughForInitialMatrix"])
        self.assertFalse(result["coverage"]["pricesValidated"])
        self.assertFalse(result["activationApproved"])
        self.assertFalse(result["calculationPerformed"])
        self.assertTrue(result["readOnly"])

    def test_metadata_only_bounded_and_ambiguous(self):
        raw=session(6)
        times=[b["openTime"] for b in raw]
        records=[(times[5],True),(times[4],False),(times[3],True),
                 (times[3],True),(times[2],True),(times[1],True),(times[0],True)]
        class Conn:
            info=SimpleNamespace(transaction_status=TransactionStatus.IDLE)
            calls=[]
            def transaction(self):
                return nullcontext()
            def execute(self,sql,params=None):
                self.calls.append((sql,params))
                return SimpleNamespace(fetchall=lambda:records)
        conn=Conn()
        with patch.object(p,"MAX_CLOCK_RECORDS",6):
            clocks,evidence=p.read_clocks(conn,as_of=datetime(2026,11,25,20,tzinfo=timezone.utc))
        self.assertEqual(clocks,[times[1],times[2],times[5]])
        self.assertTrue(evidence["clipped"])
        self.assertEqual(evidence["ambiguousClocks"],1)
        self.assertEqual(evidence["omittedAfterCutoff"],1)
        sql,args=conn.calls[-1]
        self.assertNotIn("payload",sql)
        self.assertEqual(args[-1],7)
        self.assertEqual(conn.calls[0][0],"SET TRANSACTION READ ONLY")

    def test_clock_minimum_not_price_validation(self):
        data=p.clock_coverage([i*60000 for i in range(2400)])
        self.assertTrue(data["clockCountMeetsInitialMinimum"])
        self.assertIsNone(data["enoughForInitialMatrix"])
        self.assertFalse(data["pricesValidated"])


if __name__=="__main__":
    unittest.main()
