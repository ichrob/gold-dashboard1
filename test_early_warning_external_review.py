"""No network, no orders, no dependence on a real trading result."""
import unittest
import sys
import types
from datetime import datetime
from zoneinfo import ZoneInfo
from unittest.mock import patch
import early_warning_external_review as r

# This unit isolates the review state machine from the full portfolio module;
# each test replaces the only imported function explicitly.
sys.modules.setdefault("paper_portfolios", types.SimpleNamespace(
    warning_paper_market=lambda market, now: market))

T = int(datetime(2026,12,8,10,0,tzinfo=ZoneInfo("Europe/Zurich")).timestamp()*1000)

def market(price=100, direction="NEUTRAL", state="active", confirmation_at=None,
           analysis_bar_at=None, entry_timing="five-minute-confirmation", warning_bar_at=T):
    return dict(price=price, direction=direction, ready=True, priceFresh=True,
                confirmationAt=confirmation_at, analysisBarAt=analysis_bar_at,
                entryTiming=entry_timing,
                analysisSnapshot=dict(adx=12), dmi={"frames":{"15m":{"available":True,"direction":"LONG"}}},
                earlyWarning=dict(version="early-warning-v2", available=True, state=state,
                    comparisonOnly=True, affectsApproval=False, direction="LONG", signalBarAt=warning_bar_at,
                    expiresAt=T+15*60000, invalidationPrice=90))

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
        confirmed = market(101,"LONG", confirmation_at=T+60000,
                           analysis_bar_at=T-300000,
                           entry_timing="two-minute-follow-through-v1")
        c = advance(c,confirmed,T+60000,101)
        self.assertEqual(c["arms"]["early60"]["entryAt"],T+60000)
        self.assertEqual(c["arms"]["confirmed"]["entryAt"],T+60000)
        self.assertEqual(c["arms"]["confirmed"]["confirmationBinding"],"two-minute-follow-through-v1")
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

    @patch("paper_portfolios.warning_paper_market", side_effect=lambda m, n:m)
    def test_same_direction_different_warning_is_unpaired(self, mocked):
        c=advance(r.seed(market(),q(),T),market(),T)
        other=market(101,"LONG",confirmation_at=T+60000,analysis_bar_at=T,
                     warning_bar_at=T+300000)
        c=advance(c,other,T+60000,101)
        arm=c["arms"]["confirmed"]
        self.assertEqual(arm["status"],"waiting")
        self.assertEqual(arm["unpairedObservations"],1)
        self.assertEqual(arm["lastUnpairedReason"],"different-warning-episode")

    @patch("paper_portfolios.warning_paper_market", side_effect=lambda m, n:m)
    def test_normal_confirmation_uses_real_close_time(self, mocked):
        c=advance(r.seed(market(),q(),T),market(),T)
        for offset in (60000,120000,180000,240000):
            c=advance(c,market(),T+offset)
        normal=market(101,"LONG",confirmation_at=T+300000,analysis_bar_at=T)
        c=advance(c,normal,T+300000,101)
        arm=c["arms"]["confirmed"]
        self.assertEqual(arm["entryAt"],T+300000)
        self.assertEqual(arm["confirmationAt"],T+300000)
        self.assertEqual(arm["confirmationBinding"],"five-minute-confirmation")

    @patch("paper_portfolios.warning_paper_market", side_effect=lambda m, n:m)
    def test_missing_confirmation_source_never_pairs(self, mocked):
        c=advance(r.seed(market(),q(),T),market(),T)
        c=advance(c,market(101,"LONG"),T+60000,101)
        arm=c["arms"]["confirmed"]
        self.assertEqual(arm["status"],"waiting")
        self.assertEqual(arm["lastUnpairedReason"],"confirmation-source-missing")

    @patch("paper_portfolios.warning_paper_market", side_effect=lambda m, n:m)
    def test_accelerated_confirmation_keeps_distinct_time_bases(self, mocked):
        c=advance(r.seed(market(),q(),T),market(),T)
        bad=market(101,"LONG",confirmation_at=T+60000,analysis_bar_at=T,
                   entry_timing="two-minute-follow-through-v1")
        c=advance(c,bad,T+60000,101)
        self.assertEqual(c["arms"]["confirmed"]["status"],"waiting")
        self.assertEqual(c["arms"]["confirmed"]["lastUnpairedReason"],
                         "accelerated-confirmation-setup-unbound")

    def test_external_only(self):
        with patch.dict("os.environ",{"RENDER":"true"}):
            with self.assertRaises(RuntimeError): r.external_only()

if __name__ == "__main__":
    unittest.main()

