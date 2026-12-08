"""No network, no orders, no dependence on a real trading result."""
import unittest
import sys
import types
import sqlite3
import tempfile
from datetime import datetime
from pathlib import Path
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

    def test_separate_receipt_is_append_only_and_conflict_fails(self):
        with tempfile.TemporaryDirectory() as folder:
            state = Path(folder)/"review.sqlite3"
            digest = "a"*64
            first = r.record_receipt(state, 11, digest, "failed", T, "RuntimeError")
            self.assertEqual(first["state"], "failed")
            # A later duplicate is explicit but cannot rewrite prior evidence.
            second = r.record_receipt(state, 11, digest, "skipped", T+1, "duplicate")
            self.assertEqual(second, first)
            with self.assertRaisesRegex(ValueError, "conflicting review receipt"):
                r.record_receipt(state, 11, "b"*64, "skipped", T+2, "duplicate")
            self.assertEqual(r.report(state)["researchReceiptStates"],
                             {"committed": 0, "skipped": 0, "failed": 1})

    def test_research_state_and_committed_receipt_roll_back_together(self):
        with tempfile.TemporaryDirectory() as folder:
            state = Path(folder)/"review.sqlite3"
            with sqlite3.connect(state) as db:
                r._initialize(db)
                with self.assertRaises(RuntimeError):
                    with db:
                        db.execute("INSERT INTO review VALUES('case',1,'{}')")
                        r._write_receipt(db, 12, "c"*64, "committed", T, "started")
                        raise RuntimeError("simulated interruption")
                self.assertEqual(db.execute("SELECT count(*) FROM review").fetchone()[0], 0)
                self.assertEqual(db.execute("SELECT count(*) FROM review_receipts").fetchone()[0], 0)

    def test_skipped_receipt_marks_duplicate_without_research_replay(self):
        with tempfile.TemporaryDirectory() as folder:
            state = Path(folder)/"review.sqlite3"
            saved = r.record_receipt(state, 13, "d"*64, "skipped", T, "duplicate")
            self.assertEqual(saved["state"], "skipped")
            self.assertEqual(saved["outcome"], "duplicate")
            self.assertEqual(r.report(state)["cases"], 0)

    def test_research_adapter_does_not_change_shared_market_contract(self):
        root = Path(__file__).parent
        shared = (root/"background_analysis.js").read_text()
        adapter = (root/"ops/classic-repeat/analyze.cjs").read_text()
        writer = (root/"paper_classic_writer.py").read_text()
        self.assertIn("confirmationAt:signalState.confirmationAt||null", shared)
        self.assertNotIn("entryTiming:signalState.entryTiming||'five-minute-confirmation',confirmationAt,baseDirection", shared)
        self.assertIn("reviewMarket = {...market}", adapter)
        self.assertIn("reviewMarket.confirmationAt = reviewMarket.analysisBarAt + 300000", adapter)
        self.assertIn("analysis.get('reviewMarket') or analysis['market']", writer)
        self.assertIn("'skipped', current_ms(), 'duplicate'", writer)
        self.assertIn("receipt={'slot':slot,'inputSha':digest,'observedAt':end}", writer)
        self.assertIn("'failed', current_ms(), type(exc).__name__", writer)

if __name__ == "__main__":
    unittest.main()


