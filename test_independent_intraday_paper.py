"""Prospective early800/flex1000 paper-account regressions, no broker access."""
import copy
import json
import unittest
from datetime import datetime, timezone

import independent_intraday_paper as paper
import intraday_timing_study as timing

NOW=int(datetime(2026,11,23,11,15,tzinfo=timezone.utc).timestamp()*1000)
MINUTE=60000


def fixture(side="LONG"):
    sign=1 if side=="LONG" else -1
    rows=[]
    for i in range(120):
        at=NOW-(120-i)*MINUTE
        opening=3650+sign*i*.04
        closing=opening+sign*(3 if i==119 else .04)
        rows.append(dict(openTime=at,open=opening,high=max(opening,closing)+1.,
            low=min(opening,closing)-1.,close=closing,source="original MT5",
            instrument="XAU/USD",isOpen=False,providerIsOpen=False,estimated=False))
    five=timing.aggregate(rows,5,NOW)
    fifteen=timing.aggregate(rows,15,NOW)
    def project(rows):
        return [dict(openTime=b["openTime"],open=b["open"],high=b["high"],
            low=b["low"],close=b["close"],source="original MT5",
            instrument="XAU/USD",isOpen=False,providerIsOpen=False,
            estimated=False) for b in rows]
    spot=rows[-1]["close"]+sign*.05
    bundle=dict(spots=dict(xaus=spot,xaus_is_spot=True,
        is_genuine_xauusd_spot=True,estimated=False,
        spot_price_as_of=datetime.fromtimestamp(NOW/1000,timezone.utc).isoformat()),
        history=dict(bars_by_tf={"1m":rows,"5m":project(five),
                                  "15m":project(fifteen)}))
    market=dict(ready=True,priceFresh=True,direction="NEUTRAL",
                dataAt=NOW)
    return bundle,market


def next_spot(bundle, at, value):
    result=copy.deepcopy(bundle)
    result["spots"]["xaus"]=value
    result["spots"]["spot_price_as_of"]=datetime.fromtimestamp(
        at/1000,timezone.utc).isoformat()
    return result


class IndependentPaperTests(unittest.TestCase):
    def test_two_new_accounts_open_on_fresh_neutral_main_in_both_directions(self):
        for side in ("LONG","SHORT"):
            with self.subTest(side=side):
                bundle,market=fixture(side)
                original=copy.deepcopy(bundle)
                state=paper.advance(paper.seed(NOW),bundle,market,NOW)
                self.assertEqual(bundle,original)
                self.assertEqual(set(state["accounts"]),{"early800","flex1000"})
                for name,capital in (("early800",800),("flex1000",1000)):
                    arm=state["accounts"][name]
                    self.assertEqual(arm["entries"],1,(name,arm["lastWait"]))
                    self.assertEqual(arm["opportunities"],1)
                    self.assertEqual(arm["initialEur"],capital)
                    self.assertEqual(arm["balanceEur"],capital)
                    self.assertEqual(arm["position"]["direction"],side)
                    self.assertFalse(arm["position"]["realOrders"])
                    self.assertFalse(arm["position"]["productProfitVerified"])
                    self.assertFalse(arm["position"]["brokerFillVerified"])
                    self.assertLessEqual(arm["position"]["allocatedEur"],
                        capital*paper.PROFILES[name]["exposureCap"])
                    expected_risk=arm["position"]["allocatedEur"]*(
                        paper.VARIABLE_ROUND_TRIP_COST+
                        paper.LEVERAGE_PROXY*arm["position"]["risk"]/
                        arm["position"]["entrySpot"])+paper.FIXED_ROUND_TRIP_COST_EUR
                    self.assertLessEqual(expected_risk,capital*.01+1e-8)
                again=paper.advance(state,bundle,market,NOW)
                self.assertEqual(again,state)

    def test_flex1000_can_enter_on_original_1m_between_5m_closes(self):
        # Move every original minute candle two minutes forward. Its new 1m
        # impulse is fully closed; original 5m source's last close is 2m old.
        bundle,market=fixture("LONG")
        later=NOW+2*MINUTE
        for candle in bundle["history"]["bars_by_tf"]["1m"]:
            candle["openTime"]+=2*MINUTE
        bundle["spots"]["spot_price_as_of"]=datetime.fromtimestamp(
            later/1000,timezone.utc).isoformat()
        market["dataAt"]=later
        state=paper.advance(paper.seed(later),bundle,market,later)
        self.assertEqual(state["accounts"]["early800"]["entries"],0)
        self.assertEqual(state["accounts"]["early800"]["lastWait"],
                         "five-minute-signal-not-fresh")
        self.assertEqual(state["accounts"]["flex1000"]["entries"],1,
                         state["accounts"]["flex1000"]["lastWait"])
        self.assertEqual(state["accounts"]["flex1000"]["position"]["signalKind"],
                         "original-1m-follow-through")
        # The 1m account never depends on another quote provider's 5m feed.
        bundle["history"]["bars_by_tf"].pop("5m")
        fresh=paper.advance(paper.seed(later),bundle,market,later)
        self.assertEqual(fresh["accounts"]["flex1000"]["entries"],1)
        self.assertEqual(fresh["accounts"]["early800"]["entries"],0)

    def test_fresh_observed_exit_books_model_only_profit_not_product_fill(self):
        bundle,market=fixture("LONG")
        started=paper.advance(paper.seed(NOW),bundle,market,NOW)
        result=paper.advance(started,next_spot(bundle,NOW+10000,
                             bundle["spots"]["xaus"]+25.),market,NOW+11000)
        for name in paper.PROFILES:
            row=result["accounts"][name]
            self.assertEqual(row["exits"],1)
            self.assertIsNone(row["position"])
            self.assertGreater(row["balanceEur"],row["initialEur"])
            self.assertTrue(row["recent"][-1]["spotProxyOnly"])
            self.assertFalse(row["recent"][-1]["productProfitVerified"])
            self.assertFalse(row["recent"][-1]["brokerFillVerified"])
        class Conn:
            def execute(self,*args):return self
            def fetchone(self):return (result,)
        report=paper.report(Conn())
        self.assertEqual(report["accountCount"],2)
        self.assertTrue(report["accounts"][0]["modelOnly"])
        self.assertFalse(report["productProfitVerified"])
        self.assertFalse(report["realOrders"])
        self.assertNotIn("isin",json.dumps(report).lower())

    def test_original_input_gaps_do_not_forge_outcomes_or_fill(self):
        bundle,market=fixture()
        baseline=paper.advance(paper.seed(NOW),bundle,market,NOW)
        unknown=paper.advance(baseline,next_spot(bundle,NOW+99000,
                        bundle["spots"]["xaus"]+20),market,NOW+100000)
        for name in paper.PROFILES:
            a=unknown["accounts"][name]
            self.assertEqual(a["exits"],0)
            self.assertEqual(a["inconclusive"],1)
            self.assertIsNone(a["markedEquityEur"])
            self.assertIsNone(a["position"])  # Quarantined, not sold.
            self.assertEqual(len(a["unresolvedCases"]),1)
            self.assertTrue(a["unresolvedCases"][0]["position"]["unresolved"])
            self.assertEqual(a["balanceEur"],a["initialEur"])
            self.assertGreater(a["quarantinedExposureEur"],0)
            self.assertFalse(a["unresolvedCases"][0]["brokerFillVerified"])
        # No retrospective repair when an original spot appears later.
        resumed=paper.advance(unknown,next_spot(bundle,NOW+110000,
                           bundle["spots"]["xaus"]+20),market,NOW+111000)
        self.assertEqual(resumed["accounts"]["early800"]["exits"],0)
        self.assertIsNone(resumed["accounts"]["flex1000"]["markedEquityEur"])
        self.assertEqual(resumed["accounts"]["flex1000"]["entries"],1)
        self.assertEqual(resumed["accounts"]["flex1000"]["inconclusive"],1)
        class Conn:
            def execute(self,*args):return self
            def fetchone(self):return (resumed,)
        report=paper.report(Conn())
        self.assertTrue(all(row["totalEquityUnknown"] for row in report["accounts"]))
        self.assertTrue(all(row["quarantinedCases"]==1 for row in report["accounts"]))
        self.assertTrue(all(row["availableNewBudgetEur"]<row["initialEur"]
                            for row in report["accounts"]))
        self.assertTrue(all(row["markedSpotProxyEquityEur"] is None
                            for row in report["accounts"]))

    def test_fresh_entry_after_gap_only_from_unencumbered_capital(self):
        bundle,market=fixture()
        baseline=paper.advance(paper.seed(NOW),bundle,market,NOW)
        unknown=paper.advance(baseline,next_spot(bundle,NOW+99000,
                    bundle["spots"]["xaus"]+20),market,NOW+100000)
        # Entirely NEW original source candles 15m later; no reused bar/stop fill.
        later=NOW+15*MINUTE
        fresh=copy.deepcopy(bundle)
        for bars in fresh["history"]["bars_by_tf"].values():
            for row in bars:
                row["openTime"]+=15*MINUTE
        fresh["spots"]["spot_price_as_of"]=datetime.fromtimestamp(
            later/1000,timezone.utc).isoformat()
        market=dict(market,dataAt=later)
        advanced=paper.advance(unknown,fresh,market,later)
        for name,policy in paper.PROFILES.items():
            row=advanced["accounts"][name]
            self.assertEqual(row["entries"],2,(name,row["lastWait"]))
            self.assertEqual(row["exits"],0)
            self.assertEqual(row["inconclusive"],1)
            self.assertEqual(len(row["unresolvedCases"]),1)
            self.assertIsNone(row["markedEquityEur"])
            self.assertLessEqual(row["position"]["allocatedEur"],
                (row["balanceEur"]-row["quarantinedExposureEur"])*policy["exposureCap"]+1e-7)
        self.assertEqual(advanced["accounts"]["flex1000"]["unresolvedCases"][0]
                         ["position"]["entrySourceAt"],NOW)

    def test_previous_unresolved_migrates_once_without_double_counting(self):
        bundle,market=fixture()
        state=paper.advance(paper.seed(NOW),bundle,market,NOW)
        arm=state["accounts"]["early800"]
        arm["position"]["unresolved"]=True
        arm["inconclusive"]=1  # Previous version already counted the gap.
        next_state=paper.advance(state,bundle,market,NOW+10000)
        a=next_state["accounts"]["early800"]
        self.assertEqual(a["inconclusive"],1)
        self.assertEqual(len(a["unresolvedCases"]),1)
        self.assertIsNone(a["position"])
        again=paper.advance(next_state,bundle,market,NOW+20000)
        self.assertEqual(again["accounts"]["early800"]["inconclusive"],1)
        self.assertEqual(len(again["accounts"]["early800"]["unresolvedCases"]),1)

    def test_missing_source_or_15m_context_has_explicit_wait(self):
        bundle,market=fixture()
        missing=copy.deepcopy(bundle)
        missing["history"]["bars_by_tf"]["15m"][-1]["estimated"]=True
        out=paper.advance(paper.seed(NOW),missing,market,NOW)
        self.assertEqual(out["accounts"]["early800"]["entries"],0)
        self.assertEqual(out["accounts"]["early800"]["lastWait"],"no-15m-alignment")
        self.assertEqual(out["accounts"]["flex1000"]["entries"],1)
        missing=copy.deepcopy(bundle)
        missing["history"]["bars_by_tf"]["1m"][-1]["estimated"]=True
        out=paper.advance(paper.seed(NOW),missing,market,NOW)
        self.assertEqual(out["accounts"]["flex1000"]["entries"],0)
        self.assertEqual(out["accounts"]["flex1000"]["lastWait"],"minute-evidence-invalid")
        no_spot=copy.deepcopy(bundle)
        no_spot["spots"]["spot_price_as_of"]=datetime.fromtimestamp(
            (NOW-180000)/1000,timezone.utc).isoformat()
        out=paper.advance(paper.seed(NOW),no_spot,market,NOW)
        self.assertEqual(sum(a["entries"] for a in out["accounts"].values()),0)

    def test_confirmed_opposite_main_signal_is_a_veto_not_neutral(self):
        bundle,market=fixture("LONG")
        market["direction"]="SHORT"
        state=paper.advance(paper.seed(NOW),bundle,market,NOW)
        self.assertEqual(sum(a["entries"] for a in state["accounts"].values()),0)
        for a in state["accounts"].values():
            self.assertEqual(a["lastWait"],"confirmed-main-opposes")

    def test_previous_paper_profiles_remain_exactly_separate(self):
        import paper_portfolios
        self.assertEqual(len(paper_portfolios.POLICIES),15)
        self.assertNotIn("early800",paper_portfolios.POLICIES)
        self.assertNotIn("flex1000",paper_portfolios.POLICIES)
        self.assertEqual(paper_portfolios.POLICIES["trend800nov"]["initial_capital_eur"],800)
        self.assertEqual(paper_portfolios.POLICIES["normal1000nov"]["initial_capital_eur"],1000)
        self.assertNotEqual(paper.VERSION,paper_portfolios.RELAUNCH_ID)

    def test_first_persisted_tick_starts_at_the_real_clock_without_backfill(self):
        class DB:
            def __init__(self):self.payload=None;self.calls=[]
            def execute(self,sql,args=()):
                self.calls.append(sql)
                if sql.startswith("INSERT INTO bob_independent_intraday_paper"):
                    self.payload=json.loads(args[1])
                return self
            def fetchone(self):return (self.payload,) if self.payload else None
        db=DB();bundle,market=fixture()
        paper.tick(db,bundle,market,NOW)
        self.assertEqual(db.payload["startedAt"],NOW)
        self.assertEqual(db.payload["accounts"]["early800"]["entries"],1)
        paper.tick(db,bundle,market,NOW)
        self.assertEqual(db.payload["accounts"]["early800"]["entries"],1)
        self.assertFalse(any("bob_paper_control_" in q for q in db.calls))


if __name__=="__main__":
    unittest.main()
