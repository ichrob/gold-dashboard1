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
        self.assertEqual(report["safetyPolicy"]["paperStopRiskBudgetPct"],1.)
        self.assertEqual(report["safetyPolicy"]["paperDayLossLimitPct"],3.)
        self.assertFalse(report["safetyPolicy"]["actualKoGapVerified"])
        self.assertTrue(report["safetyPolicy"]["unknownGapNotSettled"])
        self.assertNotIn("isin",json.dumps(report).lower())

    def test_original_input_gaps_do_not_forge_outcomes_or_fill(self):
        bundle,market=fixture()
        baseline=paper.advance(paper.seed(NOW),bundle,market,NOW)
        # An original gap invalidates any idealized stop/target settlement.
        unknown=paper.advance(baseline,next_spot(bundle,NOW+99000,
                        bundle["spots"]["xaus"]+20),market,NOW+100000)
        for name in paper.PROFILES:
            a=unknown["accounts"][name]
            self.assertEqual(a["exits"],0)
            self.assertEqual(a["inconclusive"],1)
            self.assertIsNone(a["markedEquityEur"])
            self.assertTrue(a["position"]["unresolved"])
            self.assertEqual(a["balanceEur"],a["initialEur"])
        # New original spot starts a separate prospective study epoch;
        # unknown prior position is quarantined, NEVER marked as profit/loss.
        resumed=paper.advance(unknown,next_spot(bundle,NOW+110000,
                           bundle["spots"]["xaus"]+20),market,NOW+111000)
        for name in paper.PROFILES:
            a=resumed["accounts"][name]
            self.assertEqual(a["epoch"],2)
            self.assertEqual(a["priorEpochs"],1)
            self.assertEqual(a["entries"],0)
            self.assertEqual(a["exits"],0)
            self.assertEqual(a["archivedEntries"],1)
            self.assertEqual(a["archivedOpportunities"],1)
            self.assertEqual(a["archivedInconclusive"],1)
            self.assertGreater(a["archivedUnknownCapitalAtRiskEur"],0)
            self.assertEqual(a["archivedKnownModelNetEur"],0)
            self.assertEqual(a["archivedRecent"][-1]["outcomeVerified"],False)
            self.assertIsNone(a["position"])
            self.assertEqual(a["balanceEur"],paper.PROFILES[name]["initialEur"])
        class Conn:
            def execute(self,*args):return self
            def fetchone(self):return (resumed,)
        report=paper.report(Conn())
        for row in report["accounts"]:
            self.assertEqual(row["entries"],1)
            self.assertEqual(row["opportunities"],1)
            self.assertEqual(row["currentEpochOpportunities"],0)
            self.assertEqual(row["inconclusive"],1)
            self.assertEqual(row["currentEpochEntries"],0)
            self.assertEqual(row["knownClosedNetSumAcrossIndependentEpochsEur"],0)
            self.assertGreater(row["unknownPriorCapitalAtRiskEur"],0)
            self.assertTrue(row["capitalResetIsNewIndependentPaperEpoch"])
            self.assertFalse(row["acrossEpochReturnVerified"])
            self.assertFalse(row["brokerFillVerified"])



    def test_known_closed_model_losses_survive_epoch_restart_without_fake_return(self):
        bundle,market=fixture("LONG")
        started=paper.advance(paper.seed(NOW),bundle,market,NOW)
        first=started["accounts"]["flex1000"]
        first["balanceEur"]=983.97   # Two previously observed COSTED closes
        first["entries"]=3
        first["exits"]=2
        first["wins"]=0
        first["losses"]=2
        first["opportunities"]=3
        first["inconclusive"]=1
        first["position"]["unresolved"]=True
        after=paper.advance(started,next_spot(bundle,NOW+10000,
                     bundle["spots"]["xaus"]+2),market,NOW+11000)
        arm=after["accounts"]["flex1000"]
        self.assertEqual(arm["archivedOpportunities"],3)
        self.assertEqual(arm["archivedEntries"],3)
        self.assertEqual(arm["archivedExits"],2)
        self.assertAlmostEqual(arm["archivedKnownModelNetEur"],-16.03)
        self.assertGreater(arm["archivedUnknownCapitalAtRiskEur"],0)
        self.assertEqual(arm["balanceEur"],1000.) # A new independent study
        class Conn:
            def execute(self,*args):return self
            def fetchone(self):return (after,)
        row=next(x for x in paper.report(Conn())["accounts"]
                 if x["profile"]=="flex1000")
        self.assertEqual(row["modelProfitEur"],0.)
        self.assertEqual(row["knownClosedNetSumAcrossIndependentEpochsEur"],-16.03)
        self.assertEqual(row["opportunities"],3)
        self.assertTrue(row["opportunitiesComplete"])
        self.assertTrue(row["unknownPriorCapitalAtRiskComplete"])
        self.assertEqual(row["currentEpochOpportunities"],0)
        self.assertEqual(row["exits"],2)
        self.assertEqual(row["losses"],2)
        self.assertFalse(row["acrossEpochReturnVerified"])
        self.assertTrue(row["knownNetSumIsNotContinuousAccountReturn"])
        self.assertFalse(row["brokerFillVerified"])


    def test_legacy_restart_does_not_fabricate_lost_opportunity_history(self):
        bundle,market=fixture()
        old=paper.advance(paper.seed(NOW),bundle,market,NOW)
        a=old["accounts"]["flex1000"]
        a["epoch"]=2
        a["priorEpochs"]=1
        a["archivedRecent"]=[dict(epoch=1,endedAt=NOW-1000,
                                  unknownCapitalAtRiskEur=491.9864,
                                  knownClosedModelNetEur=-16.0273)]
        a["archivedKnownModelNetEur"]=-16.0273
        a.pop("archivedUnknownCapitalAtRiskEur")
        a.pop("archivedOpportunities")
        a.pop("opportunityHistoryComplete")
        a.pop("unknownRiskHistoryComplete")
        class Conn:
            def execute(self,*args):return self
            def fetchone(self):return (old,)
        row=next(x for x in paper.report(Conn())["accounts"]
                 if x["profile"]=="flex1000")
        self.assertEqual(row["knownClosedNetSumAcrossIndependentEpochsEur"],-16.03)
        self.assertEqual(row["opportunities"],1)  # Lower bound, not reconstructed.
        self.assertFalse(row["opportunitiesComplete"])
        self.assertTrue(row["opportunitiesLowerBound"])
        self.assertAlmostEqual(row["unknownPriorCapitalAtRiskEur"],491.99)
        self.assertTrue(row["unknownPriorCapitalAtRiskComplete"])
        a["position"]["unresolved"]=True
        following=paper.advance(old,next_spot(bundle,NOW+10000,
                        bundle["spots"]["xaus"]+2),market,NOW+11000)
        b=following["accounts"]["flex1000"]
        self.assertFalse(b["opportunityHistoryComplete"])
        self.assertTrue(b["unknownRiskHistoryComplete"])
        self.assertEqual(b["archivedOpportunities"],1)
        self.assertGreater(b["archivedUnknownCapitalAtRiskEur"],491.9864)

    def test_legacy_rotated_archive_reports_unknown_risk_lower_bound(self):
        bundle,market=fixture()
        state=paper.advance(paper.seed(NOW),bundle,market,NOW)
        a=state["accounts"]["early800"]
        a["priorEpochs"]=12
        a["archivedRecent"]=[dict(unknownCapitalAtRiskEur=20.)
                             for _ in range(8)]
        a.pop("archivedUnknownCapitalAtRiskEur")
        a.pop("unknownRiskHistoryComplete")
        class Conn:
            def execute(self,*args):return self
            def fetchone(self):return (state,)
        row=paper.report(Conn())["accounts"][0]
        self.assertEqual(row["unknownPriorCapitalAtRiskEur"],160.)
        self.assertFalse(row["unknownPriorCapitalAtRiskComplete"])

    def test_restart_needs_future_original_signal_and_never_replays(self):
        bundle,market=fixture("LONG")
        started=paper.advance(paper.seed(NOW),bundle,market,NOW)
        unknown=paper.advance(started,next_spot(bundle,NOW+99000,
                   bundle["spots"]["xaus"]+3),market,NOW+100000)
        stale=paper.advance(unknown,bundle,market,NOW+101000)
        self.assertTrue(stale["accounts"]["flex1000"]["position"]["unresolved"])
        restarted=paper.advance(stale,next_spot(bundle,NOW+109000,
                    bundle["spots"]["xaus"]+3),market,NOW+110000)
        self.assertEqual(restarted["accounts"]["flex1000"]["epoch"],2)
        self.assertEqual(restarted["accounts"]["flex1000"]["entries"],0)
        reused=paper.advance(restarted,next_spot(bundle,NOW+118000,
                    bundle["spots"]["xaus"]+.05),market,NOW+119000)
        self.assertEqual(reused["accounts"]["flex1000"]["entries"],0)
        self.assertIn(reused["accounts"]["flex1000"]["lastWait"],
                      ("minute-history-gap", "awaiting-new-signal-after-gap",
                       "no-1m-5m-continuation"))
        new_bundle,new_market=fixture("LONG")
        later=NOW+4*MINUTE
        for candle in new_bundle["history"]["bars_by_tf"]["1m"]:
            candle["openTime"]+=4*MINUTE
        new_bundle["spots"]["spot_price_as_of"]=datetime.fromtimestamp(
            later/1000,timezone.utc).isoformat()
        new_market["dataAt"]=later
        following=paper.advance(reused,new_bundle,new_market,later)
        self.assertEqual(following["accounts"]["flex1000"]["epoch"],2)
        self.assertEqual(following["accounts"]["flex1000"]["entries"],1,
                         following["accounts"]["flex1000"]["lastWait"])
        self.assertEqual(following["accounts"]["flex1000"]["archivedEntries"],1)
        self.assertFalse(following["accounts"]["flex1000"]["position"]["realOrders"])

    def test_gap_restarts_have_daily_cap_and_never_force_settlement(self):
        bundle,market=fixture()
        state=paper.advance(paper.seed(NOW),bundle,market,NOW)
        account=state["accounts"]["early800"]
        account["position"]["unresolved"]=True
        account["epochRestartsDay"]=datetime.fromtimestamp(
            NOW/1000,timezone.utc).date().isoformat()
        account["epochRestartsToday"]=paper.MAX_EPOCH_RESTARTS_PER_DAY
        out=paper.advance(state,next_spot(bundle,NOW+10000,
                      bundle["spots"]["xaus"]+.1),market,NOW+11000)
        self.assertEqual(out["accounts"]["early800"]["epoch"],1)
        self.assertTrue(out["accounts"]["early800"]["position"]["unresolved"])
        self.assertEqual(out["accounts"]["early800"]["lastWait"],
                         "unresolved-epoch-restart-cap")
        self.assertIsNone(out["accounts"]["early800"]["markedEquityEur"])
        self.assertEqual(out["accounts"]["early800"]["balanceEur"],800.)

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
