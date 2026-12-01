import unittest
import gold_intraday_research as lab


def bars(n=2400):
    return [dict(openTime=i*60000, open=2000+i*.05,
                 high=2000+i*.05+.11, low=2000+i*.05-.10,
                 close=2000+i*.05+.01, isOpen=False,
                 source="synthetic-test", instrument="XAU/USD") for i in range(n)]


class ResearchTest(unittest.TestCase):
    def test_requires_original_closed(self):
        for patch in ({"isOpen":True},{"estimated":True},{"instrument":"OTHER"},
                      {"low":3000},{"source":None}):
            raw=bars(3)
            raw[1].update(patch)
            with self.assertRaises(ValueError):
                lab.normalize(raw)

    def test_duplicate_and_source(self):
        for patch in ({"openTime":0},{"source":"other"}):
            raw=bars(3)
            raw[1].update(patch)
            with self.assertRaises(ValueError):
                lab.normalize(raw)

    def test_features_are_causal(self):
        raw=bars(250)
        a=lab.features(lab.normalize(raw))
        b=lab.features(lab.normalize(raw[:230]))
        self.assertEqual(a[:230],b)

    def test_no_gap_bridging(self):
        raw=bars(250)
        for b in raw[225:]:
            b["openTime"]+=60000
        rows=lab.normalize(raw)
        f=lab.features(rows)
        self.assertIsNone(lab.outcome(rows,f,220,1,10,"fixed_time"))
        self.assertIsNone(f[225])

    def test_stop_before_target(self):
        rows=lab.normalize(bars(250))
        f=lab.features(rows)
        p=rows[221]["open"]
        rows[221].update(high=p+10,low=p-10)
        for d in (1,-1):
            out=lab.outcome(rows,f,220,d,10,"atr_target")
            self.assertEqual(out["reason"],"stop")
            self.assertLess(out["net"],0)

    def test_costs_reduce_net(self):
        rows=lab.normalize(bars(250))
        f=lab.features(rows)
        a=lab.outcome(rows,f,220,1,10,"fixed_time",cost_bps=0)
        b=lab.outcome(rows,f,220,1,10,"fixed_time",cost_bps=24)
        self.assertAlmostEqual(a["net"]-b["net"],.0048)

    def test_report_and_zero_trade_control(self):
        report=lab.research(bars())
        self.assertEqual(report["status"],"descriptive_only")
        self.assertEqual(report["studies"]["no_trade"]["holdout"]["trades"],0)
        self.assertEqual(report["studies"]["no_trade"]["holdout"]["netPct"],0)
        self.assertFalse(report["productNetValidated"])
        self.assertFalse(report["automaticOrder"])
        self.assertIn("historical_product_quotes_KO_FX",report["unavailable"])
        self.assertEqual(report["holdoutStartsAt"],1600*60000)

    def test_insufficient_data(self):
        self.assertEqual(lab.research(bars(100))["status"],"insufficient_data")


if __name__=="__main__":
    unittest.main()
