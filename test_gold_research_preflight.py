import unittest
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
                p.archive,"read_rows",return_value=(session(),{"sourceKey":"biquote/1m",
                    "ambiguousClocks":0})), patch.object(p.center,"run") as calc:
            result=p.probe(db)
        calc.assert_not_called()
        self.assertEqual(result["status"],"coverage_only")
        self.assertFalse(result["calculationPerformed"])
        self.assertTrue(result["readOnly"])


if __name__=="__main__":
    unittest.main()
