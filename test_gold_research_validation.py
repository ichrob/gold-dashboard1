import unittest
from datetime import datetime, timedelta, timezone
from unittest.mock import patch

import gold_research_validation as v
from test_gold_intraday_research import bars


class ValidationTest(unittest.TestCase):
    def test_bootstrap_reproducible(self):
        base = datetime(2026,1,1,tzinfo=timezone.utc)
        dates = [base+timedelta(days=i) for i in range(25)]
        days = [d.date().isoformat() for d in dates]
        trades = [dict(net=.003 if i%3 else -.005,
                       signalAt=int(d.timestamp()*1000)+j*60000)
                  for i,d in enumerate(dates[:20]) for j in range(2)]
        a = v.block_bootstrap(trades,days,draws=50)
        self.assertEqual(a,v.block_bootstrap(trades,days,draws=50))
        self.assertEqual(a["days"],25)
        self.assertLessEqual(a["netPctP05"],a["netPctMedian"])
        self.assertLessEqual(a["netPctMedian"],a["netPctP95"])

    def test_insufficient_sample(self):
        self.assertEqual(v.block_bootstrap([],[])["status"],"insufficient_sample")
        self.assertEqual(v.validate(bars(100))["status"],"insufficient_sample")

    def test_no_future_selection(self):
        raw = bars(6200)
        first = v.validate(raw)
        modified = [dict(b) for b in raw]
        cutoff = first["folds"][0]["testStartAt"]//60000
        for b in modified[cutoff:]:
            for k in ("open","high","low","close"):
                b[k] *= 1.1
        second = v.validate(modified)
        a,b = first["folds"][0],second["folds"][0]
        self.assertEqual(a["eligibleTrainingScores"],b["eligibleTrainingScores"])
        self.assertEqual(a["selected"],b["selected"])
        self.assertLess(a["trainEndAt"]+v.HOLD*60000,a["testStartAt"])

    def test_no_forced_entry(self):
        with patch.object(v.lab,"evaluate",side_effect=lambda *a, **k: dict(trades=0,netPct=0,tradeEvidence=[])):
            report = v.validate(bars(6200))
        self.assertTrue(report["folds"])
        self.assertTrue(all(x["selected"]=="no_trade" for x in report["folds"]))
        self.assertFalse(report["productNetValidated"])
        self.assertFalse(report["automaticOrder"])


if __name__=="__main__":
    unittest.main()
