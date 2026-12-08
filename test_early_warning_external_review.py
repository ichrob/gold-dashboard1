"""No network, no orders, no dependence on a real trading result."""
import unittest
from datetime import datetime
from zoneinfo import ZoneInfo
from unittest.mock import patch
import early_warning_external_review as r

T = int(datetime(2026,12,8,10,0,tzinfo=ZoneInfo("Europe/Zurich")).timestamp()*1000)

def market(price=100, direction="NEUTRAL", state="active"):
    return dict(price=price, direction=direction, ready=True, priceFresh=True,
                analysisSnapshot=dict(adx=12), dmi={"frames":{"15m":{"available":True,"direction":"LONG"}}},
                earlyWarning=dict(version="early-warning-v2", available=True, state=state,
                    comparisonOnly=True, affectsApproval=False, direction="LONG", signalBarAt=T,
                    expiresAt=T+300000, invalidationPrice=90))

def q(at=T, price=100):
    return dict(verified=True, sourceAt=at, price=price)

def entry(*args):
    return dict(status="unpriced", reason="no-verified-product")

def observe(*args):
    return None

def advance(case, m, at, price=100):
    return r.advance(case,m,q(at,price),at,{}, {},entry_fn=entry,observe_fn=observe)

class ExternalWarningReview(unittest.TestCase):
    @patch("paper_portfolios.warning_paper_market", side_effect=lambda m, n:m)
    def test_fixed_clock_and_filter(self, mocked):
        c = advance(r.seed(market(),q(),T),market(),T)
        self.assertEqual(c["arms"]["early0"]["entryAt"],T)
        self.assertEqual(c["arms"]["trend_filter"]["reason"],"sideways-filter")
        c = advance(c,market(),T+30000)
        self.assertEqual(c["arms"]["early30"]["entryAt"],T+30000)
        c = advance(c,market(101,"LONG"),T+60000,101)
        self.assertEqual(c["arms"]["early60"]["entryAt"],T+60000)
        self.assertEqual(c["arms"]["confirmed"]["entryAt"],T+60000)
        self.assertEqual(c["arms"]["early0"]["horizons"]["1"]["spotReturnPct"],1)
        self.assertEqual(c["arms"]["early0"]["horizons"]["1"]["product"]["status"],"unpriced")
        c = advance(c,market(101,"LONG"),T+90000,101)
        c = advance(c,market(101,"LONG"),T+120000,101)
        self.assertEqual(c["arms"]["early120"]["entryAt"],T+120000)

    @patch("paper_portfolios.warning_paper_market", side_effect=lambda m, n:m)
    def test_withdrawal_and_gap_never_fabricate_return(self, mocked):
        c=advance(r.seed(market(),q(),T),market(),T)
        c=advance(c,market(state="withdrawn"),T+30000)
        self.assertEqual(c["arms"]["early30"]["status"],"no-entry")
        c=advance(c,market(),T+150000)
        self.assertEqual(c["arms"]["early0"]["status"],"inconclusive")
        self.assertEqual(c["arms"]["early0"]["horizons"],{})
        summary=r.summarize([c])
        self.assertIsNone(summary["arms"]["early0"]["horizons"]["1"]["netModelEurSum"])
        self.assertFalse(summary["automaticPolicyChanges"])

    @patch("paper_portfolios.warning_paper_market", side_effect=lambda m, n:m)
    def test_duplicate_does_not_advance_or_backfill(self, mocked):
        c=advance(r.seed(market(),q(),T),market(),T)
        self.assertEqual(r.advance(c,market(),q(),T+30000,{}, {},entry_fn=entry,observe_fn=observe),c)

    @patch("paper_portfolios.warning_paper_market", side_effect=lambda m, n:m)
    def test_delay_starts_at_observed_warning_not_old_spot(self, mocked):
        observed = T + 20000
        c = r.seed(market(),q(),observed)
        c = r.advance(c,market(),q(),observed,{}, {},entry_fn=entry,observe_fn=observe)
        c = advance(c,market(),T+30000)
        self.assertEqual(c["arms"]["early30"]["status"],"waiting")
        c = advance(c,market(),T+60000)
        self.assertEqual(c["arms"]["early30"]["entryAt"],T+60000)

    @patch("paper_portfolios.warning_paper_market", side_effect=lambda m, n:m)
    def test_filter_reports_avoided_losses_without_fabricated_return(self, mocked):
        c=advance(r.seed(market(),q(),T),market(),T)
        c=advance(c,market(99),T+30000,99)
        c=advance(c,market(98),T+60000,98)
        h=r.summarize([c])["arms"]["trend_filter"]["horizons"]["1"]
        self.assertEqual(h["pairedNoEntryCases"],1)
        self.assertEqual(h["baselineDirectionalLossesAvoided"],1)
        self.assertEqual(h["observed"],0)
        self.assertIsNone(h["netModelEurSum"])

    def test_external_only(self):
        with patch.dict("os.environ",{"RENDER":"true"}):
            with self.assertRaises(RuntimeError): r.external_only()

if __name__ == "__main__":
    unittest.main()
