import math
import os
import unittest
from unittest.mock import patch

import bob_long_history_cost_study as cost
import bob_long_history_segments as segments
import gold_intraday_research as lab
from test_bob_long_history_segments import candles


class CostStudyTests(unittest.TestCase):
    def test_exact_cost_sensitivity_and_drawdown(self):
        s=cost.Stats()
        s.add(.002,8)
        s.add(-.001,8)
        r=s.report()
        self.assertAlmostEqual(r["netPct"],100*((1+.0004)*(1-.0026)-1))
        self.assertAlmostEqual(r["closedDrawdownPct"],.26)
        self.assertAlmostEqual(r["expectancyBps"],-11)
        self.assertAlmostEqual(r["grossBreakEvenBpsPerSide"],2.5)

    def test_long_loss_sequence_does_not_underflow_internal_equity(self):
        s=cost.Stats()
        for _ in range(20000):
            s.add(-.05,24)
        self.assertTrue(math.isfinite(s.report()["logEquity"]))
        self.assertAlmostEqual(s.report()["netPct"],-100.)

    def test_original_trade_parity(self):
        rows=lab.normalize(list(candles(segments.STAGES["development"][0],650)))
        f=lab.features(rows)
        old=lab.evaluate(rows,f,0,len(rows),"trend",hold=60,cost=8,return_trades=True)["tradeEvidence"]
        self.assertEqual(old,list(cost.evidence(rows,f,0,len(rows),"trend",1)))

    def test_holdout_cannot_change_scoring(self):
        start=segments.STAGES["validation"][1]-400*60000
        raw=list(candles(start,400))
        self.assertEqual(cost.score(iter(raw)),
                         cost.score(iter(raw+list(candles(start+400*60000,400)))))

    def test_same_trade_count_and_no_trade_control(self):
        report=cost.score(candles(segments.STAGES["development"][0],650))
        n=report["results"]["development"]
        self.assertEqual(n["trend:0"]["trades"],n["trend:24"]["trades"])
        self.assertEqual(n["no_trade_control:8"]["netPct"],0)
        self.assertFalse(report["holdoutScored"])
        self.assertFalse(report["productNetValidated"])

    def test_render_refused(self):
        with patch.dict(os.environ,{"RENDER":"true"}):
            with self.assertRaisesRegex(ValueError,"external executor"):
                cost.score([])


if __name__=="__main__":
    unittest.main()
