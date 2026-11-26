import unittest
import gold_product_research as p
from test_gold_intraday_research import bars

ISIN = "XX0000000001"


def fixture(side=1):
    raw = bars(3)
    barrier = 1900 if side==1 else 2100
    quotes = [dict(time=i*60000, fxTime=i*60000, isin=ISIN, side=side,
                   barrier=barrier, instrument="XAU/USD", observed=True,
                   source="synthetic-quotes", fxSource="synthetic-fx",
                   currency="EUR", bid=1.9, ask=2., fxBuy=1.01, fxSell=1.)
              for i in range(4)]
    return raw,quotes,barrier


class ProductResearchTest(unittest.TestCase):
    def test_equal_full_loss_budget(self):
        for side in (1,-1):
            raw=bars(3)
            if side==1:
                raw[1]["low"]=1900
            else:
                raw[1]["high"]=2100
            result=p.proxy_grid(raw,side)
            self.assertEqual([a["leverage"] for a in result["arms"]],list(p.LEVERS))
            self.assertTrue(result["arms"][-1]["knockedOut"])
            self.assertFalse(result["arms"][0]["knockedOut"])
            self.assertAlmostEqual(result["arms"][-1]["net"],-10.)
            self.assertTrue(all(a["stake"]+a["fees"]<=10.000001 for a in result["arms"]))
            self.assertFalse(result["productNetValidated"])

    def test_missing_path(self):
        raw=bars(3)
        raw[-1]["openTime"]+=60000
        self.assertEqual(p.proxy_grid(raw,1)["status"],"unknown_gap")

    def test_quote_cost_and_integer_quantity(self):
        raw,quotes,barrier=fixture()
        result=p.quote_replay(raw,quotes,side=1,isin=ISIN,barrier=barrier)
        self.assertEqual(result["units"],3)
        self.assertAlmostEqual(result["net"],3*1.9-3*2*1.01-2)
        self.assertFalse(result["quoteFillVerified"])
        self.assertFalse(result["productNetValidated"])

    def test_bad_quote_evidence(self):
        for change in ({"fxTime":1},{"time":1},{"isin":"other"},{"barrier":1950},
                       {"observed":False},{"ask":1.},{"estimated":True},
                       {"source":"other"}):
            raw,quotes,barrier=fixture()
            quotes[1].update(change)
            result=p.quote_replay(raw,quotes,side=1,isin=ISIN,barrier=barrier)
            self.assertTrue(result["status"].startswith("unknown"))
            self.assertNotIn("net",result)

    def test_touched_barrier_not_settlement(self):
        for side in (1,-1):
            raw,quotes,barrier=fixture(side)
            raw[1]["low" if side==1 else "high"]=barrier
            result=p.quote_replay(raw,quotes,side=side,isin=ISIN,barrier=barrier)
            self.assertEqual(result["status"],"barrier_touched_settlement_unknown")
            self.assertIsNone(result["net"])
            self.assertLess(result["zeroRecoveryStressNet"],0)

    def test_budget_exhausted_by_costs(self):
        raw,quotes,barrier=fixture()
        self.assertEqual(p.proxy_grid(raw,1,capital=100)["status"],"insufficient_budget")
        self.assertEqual(p.quote_replay(raw,quotes,side=1,isin=ISIN,barrier=barrier,
                                        capital=100)["status"],"insufficient_budget")

    def test_paired_window_coverage(self):
        raw=bars(9)
        raw[1]["low"]=1900
        windows=[dict(start=0,end=120000,side=1),
                 dict(start=180000,end=300000,side=-1),
                 dict(start=360000,end=600000,side=1)]
        result=p.compare_fixed_windows(raw,windows)
        self.assertEqual(result["unknownWindows"],1)
        self.assertTrue(all(a["trades"]==2 for a in result["arms"]))
        self.assertEqual(result["arms"][-1]["knockouts"],1)
        self.assertFalse(result["productNetValidated"])

    def test_overlapping_windows_rejected(self):
        with self.assertRaises(ValueError):
            p.compare_fixed_windows(bars(9),[
                dict(start=0,end=120000,side=1),
                dict(start=120000,end=240000,side=-1)])

if __name__=="__main__":
    unittest.main()
