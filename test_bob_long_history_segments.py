import os
import unittest
from unittest.mock import patch

import bob_long_history_segments as s
import gold_intraday_research as lab


def candles(start, n):
    for i in range(n):
        p=1900+0.03*i+0.5*(i%11)
        yield dict(openTime=start+i*60000, instrument="XAU/USD",
                   source="synthetic", isOpen=False, open=p, high=p+0.5,
                   low=p-0.5, close=p+0.1)


class SegmentTests(unittest.TestCase):
    def test_segments_and_order(self):
        self.assertEqual([len(b) for b in s.sessions([*candles(0,3),*candles(300000,2)])],[3,2])
        with self.assertRaises(ValueError):
            list(s.sessions([*candles(0,3),*candles(60000,2)]))

    def test_budget_fails_instead_of_reset(self):
        with self.assertRaisesRegex(ValueError,"safe budget"):
            list(s.sessions(candles(0,4),limit=3))

    def test_render_refused_even_on_direct_score(self):
        with patch.dict(os.environ, {"RENDER_SERVICE_ID":"test"}):
            with self.assertRaisesRegex(ValueError,"external executor"):
                s.score([], "development")

    def test_holdout_remains_locked(self):
        with self.assertRaisesRegex(ValueError,"holdout locked"):
            s.score([], "holdout")

    def test_cross_boundary_prior_prefix_and_no_future(self):
        cutoff=s.STAGES["validation"][0]
        raw=list(candles(cutoff-250*60000,650))
        with patch.object(lab,"features",wraps=lab.features) as f:
            report=s.score(iter(raw),"validation")
            self.assertEqual(f.call_count,1)
            self.assertEqual(f.call_args.args[0][0]["openTime"],raw[0]["openTime"])
        self.assertEqual(report["counts"]["bars"],400)
        self.assertFalse(report["holdoutOpened"])
        self.assertFalse(report["strategySelected"])

    def test_future_does_not_change_development(self):
        cutoff=s.STAGES["development"][1]
        raw=list(candles(cutoff-400*60000,400))
        future=list(candles(cutoff,100))
        self.assertEqual(s.score(iter(raw),"development"),
                         s.score(iter(raw+future),"development"))

    def test_normalized_equity_matches_original(self):
        start=s.STAGES["development"][0]
        raw=list(candles(start,600))
        rows=lab.normalize(raw)
        features=lab.features(rows)
        direct=lab.evaluate(rows,features,0,len(rows),"trend",hold=60,cost=8)
        segmented=s.score(iter(raw),"development")["results"]["trend:8"]
        self.assertEqual(segmented["trades"],direct["trades"])
        self.assertAlmostEqual(segmented["netPct"],direct["netPct"])
        self.assertAlmostEqual(segmented["closedDrawdownPct"],direct["maxDrawdownPct"])

    def test_no_trade_control(self):
        report=s.score(candles(s.STAGES["development"][0],350),"development")
        self.assertEqual(report["results"]["no_trade_control:8"]["trades"],0)
        self.assertFalse(report["productNetValidated"])

    def test_cross_session_compounding(self):
        a=s.Stats()
        rows=[dict(openTime=0),dict(openTime=60000)]
        for v in (.1,-.1,.05):
            a.add(dict(net=v,direction=1,signalAt=0,end=1),rows)
        self.assertAlmostEqual(a.report()["netPct"],100*(1.1*.9*1.05-1))
        self.assertAlmostEqual(a.report()["closedDrawdownPct"],10)


if __name__ == "__main__":
    unittest.main()
