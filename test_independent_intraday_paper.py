"""Prospective original and three matched EMA paper-account regressions."""
import copy
import json
import os
from unittest.mock import patch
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
    def test_all_mature_accounts_open_on_fresh_neutral_main_in_both_directions(self):
        for side in ("LONG","SHORT"):
            with self.subTest(side=side):
                bundle,market=fixture(side)
                original=copy.deepcopy(bundle)
                state=paper.advance(paper.seed(NOW-2*MINUTE),bundle,market,NOW)
                self.assertEqual(bundle,original)
                self.assertEqual(set(state["accounts"]),set(paper.PROFILES))
                for name,policy in paper.PROFILES.items():
                    capital=policy["initialEur"]
                    arm=state["accounts"][name]
                    if name == "ema_fixedatr1000":
                        # A real 1.5 ATR denial, not an artificial entry.
                        self.assertEqual(arm["entries"],0)
                        self.assertEqual(arm["opportunities"],0)
                        self.assertEqual(arm["lastWait"],"ema-over-1p5-atr")
                        self.assertEqual(arm["emaRejectedChecks"],1)
                        self.assertIsNone(arm["position"])
                        continue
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
        started=paper.advance(paper.seed(NOW-2*MINUTE),bundle,market,NOW)
        result=paper.advance(started,next_spot(bundle,NOW+10000,
                             bundle["spots"]["xaus"]+25.),market,NOW+11000)
        for name in paper.PROFILES:
            row=result["accounts"][name]
            if name == "ema_fixedatr1000":
                self.assertEqual(row["exits"],0)
                self.assertEqual(row["balanceEur"],row["initialEur"])
                self.assertIsNone(row["position"])
                self.assertEqual(row["recent"],[])
                continue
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
        self.assertEqual(report["accountCount"],len(paper.PROFILES))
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
        baseline=paper.advance(paper.seed(NOW-2*MINUTE),bundle,market,NOW)
        # An original gap invalidates any idealized stop/target settlement.
        unknown=paper.advance(baseline,next_spot(bundle,NOW+99000,
                        bundle["spots"]["xaus"]+20),market,NOW+100000)
        for name in paper.PROFILES:
            a=unknown["accounts"][name]
            if name == "ema_fixedatr1000":
                self.assertEqual(a["entries"],0)
                self.assertEqual(a["inconclusive"],0)
                self.assertIsNone(a["position"])
                self.assertEqual(a["balanceEur"],1000.)
                continue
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
            if name == "ema_fixedatr1000":
                self.assertEqual(a["epoch"],1)
                self.assertEqual(a["archivedEntries"],0)
                self.assertEqual(a["archivedInconclusive"],0)
                self.assertIsNone(a["position"])
                continue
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
            if row["profile"] == "ema_fixedatr1000":
                self.assertEqual(row["entries"],0)
                self.assertEqual(row["inconclusive"],0)
                self.assertFalse(row["capitalResetIsNewIndependentPaperEpoch"])
                self.assertTrue(row["acrossEpochReturnVerified"])
                continue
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
        state=paper.advance(paper.seed(NOW-2*MINUTE),bundle,market,NOW)
        self.assertEqual(sum(a["entries"] for a in state["accounts"].values()),0)
        for name,a in state["accounts"].items():
            self.assertEqual(a["lastWait"],
                             "ema-over-1p5-atr" if name == "ema_fixedatr1000"
                             else "confirmed-main-opposes")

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




    def test_minute_source_audit_runs_when_position_open_without_changing_trades(self):
        bundle,market=fixture("LONG")
        started=paper.advance(paper.seed(NOW),bundle,market,NOW)
        self.assertEqual(started["originalMinuteSourceAudit"]["status"],
                         "valid-original-1m")
        self.assertEqual(started["originalMinuteSourceAudit"]["checks"],1)
        self.assertIsNotNone(started["accounts"]["flex1000"]["position"])
        damaged=next_spot(bundle,NOW+MINUTE,bundle["spots"]["xaus"]+.05)
        damaged["history"]["bars_by_tf"]["1m"][-1]["estimated"]=True
        advanced=paper.advance(started,damaged,market,NOW+MINUTE)
        self.assertIsNotNone(advanced["accounts"]["flex1000"]["position"])
        audit=advanced["originalMinuteSourceAudit"]
        self.assertEqual(audit["validatorCode"],"minute-evidence-invalid")
        self.assertEqual(audit["reasonCodes"]["estimated-minute"],1)
        self.assertEqual(audit["checks"],2)
        self.assertEqual(audit["failedChecks"],1)
        self.assertTrue(audit["readOnly"])
        self.assertFalse(audit["originalDataReconstructed"])
        self.assertFalse(audit["tradeRulesChanged"])
        self.assertFalse(audit["brokerFillVerified"])
        # Less than 60 seconds later: no repeated full 120-minute scans.
        near=next_spot(bundle,NOW+MINUTE+10000,bundle["spots"]["xaus"]+.05)
        again=paper.advance(advanced,near,market,NOW+MINUTE+11000)
        self.assertEqual(again["originalMinuteSourceAudit"],audit)
        self.assertEqual(again["accounts"]["flex1000"]["entries"],
                         advanced["accounts"]["flex1000"]["entries"])
        # Following minute, the new valid source restores the monitor.
        fresh=next_spot(bundle,NOW+2*MINUTE+10000,bundle["spots"]["xaus"]+.06)
        for candle in fresh["history"]["bars_by_tf"]["1m"]:
            candle["openTime"]+=2*MINUTE
        recovered=paper.advance(again,fresh,market,NOW+2*MINUTE+11000)
        self.assertEqual(recovered["originalMinuteSourceAudit"]["status"],
                         "valid-original-1m")
        self.assertEqual(recovered["originalMinuteSourceAudit"]["checks"],3)
        self.assertEqual(recovered["originalMinuteSourceAudit"]["failedChecks"],1)
        self.assertEqual(recovered["originalMinuteSourceAudit"]["missingOriginalMinutes"],0)

    def test_source_audit_distinguishes_missing_identity_and_validates_report(self):
        bundle,market=fixture("LONG")
        missing=copy.deepcopy(bundle)
        missing["history"]["bars_by_tf"]["1m"][-1]["source"]=""
        state=paper.advance(paper.seed(NOW),missing,market,NOW)
        audit=state["originalMinuteSourceAudit"]
        # The strict existing validator classifies mixed blank/nonblank IDs
        # as mixed sources; the new cause counter explains the blank identity.
        self.assertEqual(audit["validatorCode"],"mixed-minute-sources")
        self.assertEqual(audit["reasonCodes"]["minute-source-identity-missing"],1)
        self.assertNotIn("xaus",json.dumps(audit).lower())
        class Conn:
            def execute(self,*args):return self
            def fetchone(self):return (state,)
        report=paper.report(Conn())
        self.assertEqual(report["originalMinuteSourceAudit"],audit)
        self.assertFalse(report["realOrders"])
        self.assertFalse(report["productProfitVerified"])

    def test_rejected_minute_quality_is_classified_without_entry_bypass(self):
        for damage,code in (
            ("duplicate","duplicate-original-minute"),
            ("estimate","estimated-minute"),
            ("instrument","instrument-not-xauusd"),
            ("open","provider-not-closed"),
            ("ohlc","malformed-original-ohlc"),
        ):
            with self.subTest(damage=damage):
                bundle,market=fixture("LONG")
                last=bundle["history"]["bars_by_tf"]["1m"][-1]
                if damage=="duplicate":
                    bundle["history"]["bars_by_tf"]["1m"].append(copy.deepcopy(last))
                elif damage=="estimate":
                    last["estimated"]=True
                elif damage=="instrument":
                    last["instrument"]="GCZ26"
                elif damage=="open":
                    last["providerIsOpen"]=True
                elif damage=="ohlc":
                    last["high"]=last["low"]-1
                state=paper.advance(paper.seed(NOW),bundle,market,NOW)
                flex=state["accounts"]["flex1000"]
                self.assertEqual(flex["entries"],0)
                self.assertEqual(flex["lastWait"],"minute-evidence-invalid")
                detail=flex["lastMinuteEvidenceQuality"]
                self.assertGreater(detail["reasonCodes"][code],0)
                self.assertFalse(detail["tradeRulesChanged"])
                self.assertFalse(detail["originalPriceRecovered"])
                self.assertFalse(detail["sourceValuesExposed"])
                self.assertNotIn("xaus",json.dumps(detail).lower())
        # Valid originals are NOT reclassified as an invalid data source.
        bundle,market=fixture("LONG")
        ok=paper.advance(paper.seed(NOW),bundle,market,NOW)
        self.assertEqual(ok["accounts"]["flex1000"]["entries"],1)
        self.assertNotIn("lastMinuteEvidenceQuality",
                         ok["accounts"]["flex1000"])

    def test_original_minute_missing_source_reports_counts_not_fake_bars(self):
        bundle,market=fixture("LONG")
        raw=bundle["history"]["bars_by_tf"]["1m"]
        bundle["history"]["bars_by_tf"]["1m"]=raw[:-1]
        state=paper.advance(paper.seed(NOW),bundle,market,NOW)
        a=state["accounts"]["flex1000"]
        self.assertEqual(a["entries"],0)
        self.assertEqual(a["lastWait"],"minute-history-gap")
        self.assertEqual(
            a["lastMinuteEvidenceQuality"]["reasonCodes"]["missing-original-minutes"],1)
        class Conn:
            def execute(self,*args):return self
            def fetchone(self):return (state,)
        row=next(x for x in paper.report(Conn())["accounts"]
                 if x["profile"]=="flex1000")
        self.assertTrue(row["minuteQualityGateCurrentlyFailed"])
        self.assertEqual(row["lastMinuteEvidenceQuality"]["missingMinutes"],1)
        self.assertFalse(row["productProfitVerified"])
        self.assertFalse(row["realOrders"])

    def test_ema_pairing_requires_same_original_identity_and_source_clocks(self):
        state=paper.seed(NOW)
        names=paper.NEW_EMA_COMPARISON_PROFILES
        for n,net in zip(names,(-3.7,-4.3,-4.0)):
            a=state["accounts"][n]
            a["entries"]=a["exits"]=1
            a["recent"]=[dict(signalKey="original:1m:LONG",
                entrySourceAt=NOW+MINUTE,exitSourceAt=NOW+2*MINUTE,
                modelNetEur=net,spotProxyOnly=True,
                productProfitVerified=False,brokerFillVerified=False)]
        cmp=paper._ema_paired_model_outcomes(state)
        self.assertTrue(cmp["commonStartTimeVerified"])
        self.assertEqual(cmp["pairedClosedCases"],1)
        self.assertAlmostEqual(cmp["differenceVsFixed1p5AtrEur"][names[0]],.6)
        self.assertFalse(cmp["strategyWinnerConfirmed"])
        self.assertFalse(cmp["productNetVerified"])
        state["accounts"][names[-1]]["recent"][0]["exitSourceAt"]+=MINUTE
        self.assertEqual(paper._ema_paired_model_outcomes(state)["pairedClosedCases"],0)
        state["accounts"][names[-1]]["recent"][0].pop("signalKey")
        incomplete=paper._ema_paired_model_outcomes(state)
        self.assertEqual(incomplete["pairedClosedCases"],0)
        self.assertEqual(incomplete["profiles"][-1]["legacyOrUnverifiedRecentCases"],1)

    def test_ema_comparison_bounded_sample_never_approves_broker(self):
        state=paper.seed(NOW)
        for n in paper.NEW_EMA_COMPARISON_PROFILES:
            a=state["accounts"][n]
            a["entries"]=a["exits"]=15
            a["recent"]=[dict(signalKey="sig:%s"%i,
                  entrySourceAt=NOW+i*MINUTE,
                  exitSourceAt=NOW+(i+1)*MINUTE,modelNetEur=-4.,
                  spotProxyOnly=True,productProfitVerified=False,
                  brokerFillVerified=False) for i in range(15)]
        cmp=paper._ema_paired_model_outcomes(state)
        self.assertEqual(cmp["pairedClosedCases"],8)
        self.assertEqual(len(cmp["pairedCases"]),8)
        self.assertFalse(cmp["completeHistoricCoverage"])
        self.assertFalse(cmp["strategyWinnerConfirmed"])
        self.assertFalse(cmp["realOrders"])

    def test_paper_entry_records_prospective_signal_key_and_costs(self):
        bundle,market=fixture("LONG")
        state=paper.advance(paper.seed(NOW),bundle,market,NOW)
        position=state["accounts"]["flex1000"]["position"]
        self.assertIsInstance(position.get("signalKey"),str)
        self.assertEqual(position["signalClosedAt"],NOW)
        finished=paper.advance(state,next_spot(bundle,NOW+10000,
                             bundle["spots"]["xaus"]+25),market,NOW+11000)
        event=finished["accounts"]["flex1000"]["recent"][-1]
        self.assertEqual(event["signalKey"],position["signalKey"])
        self.assertGreater(event["assumedRoundtripCostEur"],2)
        self.assertFalse(event["brokerFillVerified"])

    def test_ema_matched_policy_controls_same_candle_both_directions(self):
        for side in ("LONG", "SHORT"):
            with self.subTest(side=side):
                sign = 1 if side == "LONG" else -1
                five = [{"close": 3600 + sign * i * .6} for i in range(20)]
                last_ema = timing.ema([b["close"] for b in five], 20)[-1]
                reference = last_ema + sign * 4  # 2 ATR stretch
                fixed = paper._ema_gate("ema_fixedatr1000",five,reference,side,2)
                adaptive = paper._ema_gate("ema_adaptiveatr1000",five,reference,side,2)
                pct = paper._ema_gate("ema_fixedpct1000",five,reference,side,2)
                self.assertFalse(fixed["accepted"])
                self.assertEqual(fixed["reason"],"ema-over-1p5-atr")
                self.assertTrue(adaptive["accepted"])
                self.assertEqual(adaptive["limitAtr"],2.5)
                self.assertTrue(pct["accepted"])
                self.assertEqual(pct["rule"],"fixed_0p5_pct")
        # Without a verified same-direction slope, adaptive does NOT expand.
        flat = [{"close": 3600.0} for _ in range(20)]
        gate = paper._ema_gate("ema_adaptiveatr1000",flat,3604,"LONG",2)
        self.assertFalse(gate["accepted"])
        self.assertEqual(gate["limitAtr"],1.5)
        self.assertEqual(gate["reason"],"ema-over-adaptive-atr")
        self.assertFalse(paper._ema_gate(
            "ema_adaptiveatr1000", flat,3604,"LONG",None)["accepted"])

    def test_existing_paper_state_migrates_without_reset_or_backfill(self):
        bundle,market = fixture("LONG")
        previous=paper.seed(NOW-60000)
        for key in ("ema_fixedpct1000","ema_fixedatr1000","ema_adaptiveatr1000"):
            del previous["accounts"][key]
        original=copy.deepcopy(previous["accounts"])
        changed=paper.advance(previous,bundle,market,NOW)
        self.assertEqual(previous["accounts"],original)
        self.assertEqual(changed["startedAt"],NOW-60000)
        for key in ("early800","flex1000"):
            self.assertEqual(changed["accounts"][key]["startedAt"],NOW-60000)
            self.assertEqual(changed["accounts"][key]["initialEur"],original[key]["initialEur"])
        for key in ("ema_fixedpct1000","ema_fixedatr1000","ema_adaptiveatr1000"):
            self.assertEqual(changed["accounts"][key]["startedAt"],NOW)
            self.assertEqual(changed["accounts"][key]["initialEur"],1000)
            self.assertEqual(changed["accounts"][key]["entries"],0)
            self.assertIsNone(changed["accounts"][key]["position"])
            self.assertEqual(changed["accounts"][key]["epochStartedAt"],NOW)
        self.assertEqual(paper.advance(changed,bundle,market,NOW),changed)

    def test_ema_policy_distinguishes_rejections_without_fake_trades(self):
        five=[{"close":3600.0} for _ in range(20)]
        self.assertFalse(paper._ema_gate(
            "ema_fixedatr1000", five,3604,"LONG",2)["accepted"])
        self.assertFalse(paper._ema_gate(
            "ema_adaptiveatr1000", five,3604,"LONG",2)["accepted"])
        self.assertTrue(paper._ema_gate(
            "ema_fixedpct1000", five,3604,"LONG",2)["accepted"])

    def test_first_activation_never_uses_an_earlier_closed_candle(self):
        bundle,market=fixture("LONG")
        now=paper.advance(paper.seed(NOW),bundle,market,NOW)
        for name in paper.NEW_EMA_COMPARISON_PROFILES:
            self.assertEqual(now["accounts"][name]["entries"],0)
            self.assertEqual(now["accounts"][name]["lastWait"],
                             "awaiting-new-signal-after-gap")
        future=copy.deepcopy(bundle)
        later=NOW+2*MINUTE
        for b in future["history"]["bars_by_tf"]["1m"]:
            b["openTime"]+=2*MINUTE
        future["spots"]["spot_price_as_of"]=datetime.fromtimestamp(
            later/1000,timezone.utc).isoformat()
        market["dataAt"]=later
        later_state=paper.advance(now,future,market,later)
        for name in paper.NEW_EMA_COMPARISON_PROFILES:
            arm=later_state["accounts"][name]
            if name in ("ema_fixedatr1000","ema_adaptiveatr1000"):
                # Both protections may reject the fixture's 3 USD impulse;
                # an absent entry is intentional rather than a bogus fill.
                self.assertEqual(arm["entries"],0)
                self.assertEqual(arm["lastWait"],
                                 "ema-over-1p5-atr" if name == "ema_fixedatr1000"
                                 else "ema-over-adaptive-atr")
                self.assertIsNone(arm["position"])
                continue
            self.assertEqual(arm["entries"],1,arm["lastWait"])
            self.assertGreater(arm["position"]["entrySourceAt"],
                               now["accounts"][name]["startedAt"])


    def test_ema_distance_comparison_starts_no_winner_and_no_fake_pairing(self):
        original=paper.seed(NOW)
        preserved=copy.deepcopy(original)
        contrast=paper.ema_distance_comparison(original)
        self.assertEqual(original,preserved)
        self.assertEqual(contrast["status"],"collecting")
        self.assertTrue(contrast["sameStartVerified"])
        self.assertTrue(contrast["equalInitialCapitalVerified"])
        self.assertFalse(contrast["currentOpenEntryMatched"])
        self.assertFalse(contrast["descriptiveReviewReady"])
        self.assertFalse(contrast["strategyWinnerConfirmed"])
        self.assertFalse(contrast["productNetVerified"])
        self.assertIn("insufficient-closed-paper-cases",
                      contrast["reasonCodes"])
        self.assertEqual(len(contrast["accounts"]),3)
        self.assertTrue(all(a["closedModelNetEur"] == 0
                            for a in contrast["accounts"]))

    def test_ema_comparison_current_entry_is_same_but_not_historical_proof(self):
        state=paper.seed(NOW)
        opened=dict(direction="LONG",signalKind="original-1m-follow-through",
                    enteredAt=NOW+2*MINUTE,entrySourceAt=NOW+2*MINUTE,
                    entrySpot=3600.,allocatedEur=100.,risk=4.0,
                    stop=3596.,target=3607.2,realOrders=False)
        for name in paper.NEW_EMA_COMPARISON_PROFILES:
            state["accounts"][name]["position"]=copy.deepcopy(opened)
            state["accounts"][name]["entries"]=1
        cmp=paper.ema_distance_comparison(state)
        self.assertTrue(cmp["currentOpenEntryMatched"])
        self.assertTrue(cmp["currentOpenEntryApplicable"])
        self.assertFalse(cmp["historicalTradePairingVerified"])
        self.assertFalse(cmp["strategyWinnerConfirmed"])
        self.assertEqual(cmp["status"],"collecting")
        state["accounts"]["ema_adaptiveatr1000"]["position"]["stop"]=3595.
        cmp=paper.ema_distance_comparison(state)
        self.assertFalse(cmp["currentOpenEntryMatched"])
        self.assertTrue(cmp["currentOpenEntryApplicable"])

    def test_ema_comparison_fails_closed_on_gaps_epoch_reset_and_missing_arm(self):
        state=paper.seed(NOW)
        for name in paper.NEW_EMA_COMPARISON_PROFILES:
            a=state["accounts"][name]
            a["entries"]=30
            a["exits"]=30
            a["wins"]=15
            a["losses"]=15
            a["opportunities"]=30
        # Legacy exits alone can never satisfy the new forward-only gate.
        self.assertFalse(paper.ema_distance_comparison(state)["descriptiveReviewReady"])
        for name in paper.NEW_EMA_COMPARISON_PROFILES:
            state["accounts"][name]["emaForwardReview"] = dict(
                version=paper.EMA_FORWARD_VALIDATION_VERSION,
                startedAt=NOW+MINUTE, baselineExits=0, startEpoch=1,
                qualifiedClosedCases=30, excludedClosedCases=0,
                qualifiedModelNetEur=-150.0, startBalanceEur=1000.0,
                interrupted=False, modelOnly=True,realOrders=False,
                productProfitVerified=False)
            # A missing legacy opportunity history is a caveat, never a
            # license to backfill or a permanent forward-review deadlock.
            state["accounts"][name]["opportunityHistoryComplete"]=False
        clean=paper.ema_distance_comparison(state)
        self.assertEqual(clean["status"],"descriptive-review-required")
        self.assertFalse(clean["legacyOpportunityHistoryComplete"])
        self.assertFalse(clean["strategyWinnerConfirmed"])
        self.assertTrue(clean["descriptiveReviewReady"])
        broken_counts=copy.deepcopy(state)
        broken_counts["accounts"]["ema_fixedpct1000"]["entries"]=29
        self.assertIn("inconsistent-paper-trade-counts",
                      paper.ema_distance_comparison(broken_counts)["reasonCodes"])
        self.assertFalse(paper.ema_distance_comparison(
            broken_counts)["descriptiveReviewReady"])
        self.assertFalse(clean["strategyWinnerConfirmed"])
        bad=copy.deepcopy(state)
        bad["accounts"]["ema_adaptiveatr1000"]["inconclusive"]=1
        bad["accounts"]["ema_adaptiveatr1000"]["priorEpochs"]=1
        bad["accounts"]["ema_adaptiveatr1000"]["epoch"]=2
        bad["accounts"]["ema_adaptiveatr1000"][
            "emaForwardReview"]["startEpoch"]=2
        bad["accounts"]["ema_adaptiveatr1000"][
            "emaForwardReview"]["interrupted"]=True
        contrast=paper.ema_distance_comparison(bad)
        self.assertEqual(contrast["status"],"collecting")
        self.assertFalse(contrast["continuousForwardEpochs"])
        self.assertFalse(contrast["descriptiveReviewReady"])
        self.assertIn("legacy-epoch-restart",
                      contrast["legacyHistoryCaveats"])
        self.assertIn("forward-validation-interrupted",
                      contrast["reasonCodes"])
        self.assertIsNone(next(a for a in contrast["accounts"]
                               if a["profile"]=="ema_adaptiveatr1000")[
                               "closedModelNetEur"])
        del bad["accounts"]["ema_fixedatr1000"]
        missing=paper.ema_distance_comparison(bad)
        self.assertEqual(missing["status"],"awaiting-all-prospective-arms")
        self.assertIn("ema_fixedatr1000",missing["missingProfiles"])

    def test_ema_comparison_exposed_by_paper_report_without_mutation(self):
        state=paper.seed(NOW)
        class Conn:
            def execute(self,*args):return self
            def fetchone(self):return (state,)
        report=paper.report(Conn())
        self.assertEqual(report["accountCount"],5)
        contrast=report["emaDistanceComparison"]
        self.assertEqual(contrast["requiredCompletedCasesPerArm"],30)
        self.assertEqual(contrast["status"],"collecting")
        self.assertFalse(contrast["realOrders"])
        self.assertNotIn("isin",json.dumps(contrast).lower())


    def test_last_spot_proxy_exit_explains_loss_without_broker_claims(self):
        account=paper.seed(NOW)["accounts"]["ema_fixedpct1000"]
        self.assertIsNone(paper.last_completed_spot_proxy_exit(account))
        account["recent"]=[dict(
            direction="LONG",signalKind="original-1m-follow-through",
            entryAt=NOW,exitAt=NOW+120000,entrySourceAt=NOW,
            exitSourceAt=NOW+119000,exitReason="no-progress-observed",
            modelNetEur=-9.07,spotProxyOnly=True,
            productProfitVerified=False,brokerFillVerified=False)]
        result=paper.last_completed_spot_proxy_exit(account)
        self.assertEqual(result["exitReason"],"no-progress-observed")
        self.assertEqual(result["modelNetAfterAssumedCostsEur"],-9.07)
        self.assertFalse(result["productProfitVerified"])
        self.assertFalse(result["brokerFillVerified"])
        state=paper.seed(NOW)
        state["accounts"]["ema_fixedpct1000"]=account
        contrast=paper.ema_distance_comparison(state)
        row=next(x for x in contrast["accounts"]
                 if x["profile"]=="ema_fixedpct1000")
        self.assertEqual(row["lastCompletedSpotProxyExit"]["exitReason"],
                         "no-progress-observed")
        bad=copy.deepcopy(account)
        bad["recent"][-1]["exitReason"]="unknown"
        self.assertIsNone(paper.last_completed_spot_proxy_exit(bad))
        bad["recent"][-1]["exitReason"]="stop-observed"
        bad["recent"][-1]["modelNetEur"]=float("nan")
        self.assertIsNone(paper.last_completed_spot_proxy_exit(bad))


    def test_ema_forward_tracker_starts_after_legacy_and_never_backfills(self):
        old=paper.seed(NOW)
        old["checkedAt"]=NOW
        for name in paper.NEW_EMA_COMPARISON_PROFILES:
            a=old["accounts"][name]
            a.update(entries=2,exits=2,wins=0,losses=2,opportunities=2)
        newer=copy.deepcopy(old)
        newer["checkedAt"]=NOW+MINUTE
        tracked=paper._track_forward_ema_review(old,newer,NOW+MINUTE)
        for name in paper.NEW_EMA_COMPARISON_PROFILES:
            v=tracked["accounts"][name]["emaForwardReview"]
            self.assertEqual(v["baselineExits"],2)
            self.assertEqual(v["qualifiedClosedCases"],0)
            self.assertEqual(v["startedAt"],NOW+MINUTE)
        self.assertNotIn("emaForwardReview",
                         old["accounts"]["ema_fixedatr1000"])
        self.assertEqual(paper._track_forward_ema_review(tracked,tracked,NOW+MINUTE),
                         tracked)
        next_state=copy.deepcopy(tracked)
        next_state["checkedAt"]=NOW+2*MINUTE
        a=next_state["accounts"]["ema_fixedpct1000"]
        a.update(entries=3,exits=3,wins=1,losses=2,
                 opportunities=3,lastExitAt=NOW+2*MINUTE)
        a["recent"]=[dict(direction="LONG",
            signalKind="original-1m-follow-through",
            signalKey="fresh-original-bar:LONG",entryAt=NOW+MINUTE+1000,
            exitAt=NOW+2*MINUTE,entrySourceAt=NOW+MINUTE+1000,
            exitSourceAt=NOW+2*MINUTE-1000,modelNetEur=5.0,
            assumedRoundtripCostEur=2.6,spotProxyOnly=True,
            productProfitVerified=False,brokerFillVerified=False,
            exitReason="target-observed")]
        updated=paper._track_forward_ema_review(tracked,next_state,NOW+2*MINUTE)
        self.assertEqual(updated["accounts"]["ema_fixedpct1000"][
            "emaForwardReview"]["qualifiedClosedCases"],1)
        self.assertEqual(updated["accounts"]["ema_fixedpct1000"][
            "emaForwardReview"]["qualifiedModelNetEur"],5.0)
        self.assertEqual(updated["accounts"]["ema_fixedatr1000"][
            "emaForwardReview"]["qualifiedClosedCases"],0)
        self.assertEqual(tracked["accounts"]["ema_fixedpct1000"]["exits"],2)

    def test_ema_forward_validation_invalidates_gap_and_missing_original_id(self):
        old=paper.seed(NOW)
        old["checkedAt"]=NOW
        begin=copy.deepcopy(old)
        begin["checkedAt"]=NOW+MINUTE
        anchored=paper._track_forward_ema_review(old,begin,NOW+MINUTE)
        after=copy.deepcopy(anchored)
        after["checkedAt"]=NOW+2*MINUTE
        a=after["accounts"]["ema_adaptiveatr1000"]
        a.update(entries=1,exits=1,losses=1,
                 opportunities=1,lastExitAt=NOW+2*MINUTE)
        a["recent"]=[dict(direction="SHORT",
              signalKind="original-1m-follow-through",
              signalKey=None,entryAt=NOW+MINUTE+1000,
              exitAt=NOW+2*MINUTE,entrySourceAt=NOW+MINUTE+1000,
              exitSourceAt=NOW+2*MINUTE-1000,modelNetEur=-8.0,
              assumedRoundtripCostEur=2.6,spotProxyOnly=True,
              productProfitVerified=False,brokerFillVerified=False,
              exitReason="stop-observed")]
        checked=paper._track_forward_ema_review(anchored,after,NOW+2*MINUTE)
        f=checked["accounts"]["ema_adaptiveatr1000"]["emaForwardReview"]
        self.assertEqual(f["qualifiedClosedCases"],0)
        self.assertEqual(f["excludedClosedCases"],1)
        self.assertEqual(f["qualifiedModelNetEur"],0.0)
        later=copy.deepcopy(checked)
        later["checkedAt"]=NOW+3*MINUTE
        later["accounts"]["ema_adaptiveatr1000"]["inconclusive"]=1
        failed=paper._track_forward_ema_review(checked,later,NOW+3*MINUTE)
        self.assertTrue(failed["accounts"]["ema_adaptiveatr1000"][
            "emaForwardReview"]["interrupted"])
        self.assertFalse(paper.ema_distance_comparison(failed)[
            "descriptiveReviewReady"])

    def test_corrupt_forward_validation_does_not_reinitialize_clean(self):
        old=paper.seed(NOW)
        old["checkedAt"]=NOW
        a=old["accounts"]["ema_fixedatr1000"]
        a["emaForwardReview"]={"version":paper.EMA_FORWARD_VALIDATION_VERSION,
                                "startedAt":float("nan")}
        nxt=copy.deepcopy(old)
        nxt["checkedAt"]=NOW+MINUTE
        result=paper._track_forward_ema_review(old,nxt,NOW+MINUTE)
        self.assertTrue(result["accounts"]["ema_fixedatr1000"][
            "emaForwardReview"]["interrupted"])
        self.assertFalse(paper.ema_distance_comparison(result)[
            "descriptiveReviewReady"])


    def test_old_ema_epoch_gap_is_a_caveat_not_permanent_validation_lock(self):
        state=paper.seed(NOW)
        for name in paper.NEW_EMA_COMPARISON_PROFILES:
            a=state["accounts"][name]
            a.update(entries=30,exits=30,opportunities=30,
                     wins=10,losses=20)
            a["emaForwardReview"]=dict(
                version=paper.EMA_FORWARD_VALIDATION_VERSION,
                startedAt=NOW+MINUTE, baselineExits=0,startEpoch=1,
                qualifiedClosedCases=30,excludedClosedCases=0,
                qualifiedModelNetEur=-150.0,startBalanceEur=1000.,
                interrupted=False,modelOnly=True,realOrders=False,
                productProfitVerified=False)
        old_gap=state["accounts"]["ema_fixedatr1000"]
        old_gap["priorEpochs"]=1
        old_gap["epoch"]=2
        old_gap["emaForwardReview"]["startEpoch"]=2
        old_gap["opportunityHistoryComplete"]=False
        # It was a pre-validation gap. Do not pretend it never happened,
        # but do not invalidate future original-close observations either.
        contrast=paper.ema_distance_comparison(state)
        self.assertTrue(contrast["descriptiveReviewReady"])
        self.assertIn("legacy-epoch-restart", contrast["legacyHistoryCaveats"])
        self.assertFalse(contrast["continuousForwardEpochs"])
        self.assertFalse(contrast["strategyWinnerConfirmed"])
        self.assertTrue(contrast["sameForwardStartingBalance"])
        old_gap["emaForwardReview"]["startBalanceEur"]=925.
        contrasted=paper.ema_distance_comparison(state)
        self.assertIn("different-forward-start-balances",
                      contrasted["legacyHistoryCaveats"])
        self.assertFalse(contrasted["sameForwardStartingBalance"])
        self.assertFalse(contrasted["strategyWinnerConfirmed"])

    def test_ema_legacy_first_epoch_history_flag_is_not_false_alarm(self):
        state=paper.seed(NOW)
        original=copy.deepcopy(state)
        for name in paper.NEW_EMA_COMPARISON_PROFILES:
            a=state["accounts"][name]
            # These live accounts began before the completion flag existed.
            del a["opportunityHistoryComplete"]
            a["entries"]=a["exits"]=a["opportunities"]=30
            a["wins"]=10
            a["losses"]=20
        before=copy.deepcopy(state)
        result=paper.ema_distance_comparison(state)
        self.assertEqual(state,before)
        self.assertEqual(original["accounts"]["ema_fixedpct1000"]["entries"],0)
        self.assertEqual(result["status"],"collecting")
        self.assertIn("forward-validation-not-started",result["reasonCodes"])
        self.assertTrue(result["legacyOpportunityHistoryComplete"])
        self.assertFalse(result["strategyWinnerConfirmed"])
        self.assertFalse(result["productNetVerified"])
        self.assertFalse(result["historicalTradePairingVerified"])
        for a in result["accounts"]:
            self.assertTrue(a["opportunityHistoryComplete"])
            self.assertEqual(a["opportunityHistoryEvidenceBasis"],
                             "legacy-uninterrupted-first-epoch")
        # Explicit FALSE cannot be overridden by a clean first-epoch clock.
        state["accounts"]["ema_fixedatr1000"]["opportunityHistoryComplete"]=False
        blocked=paper.ema_distance_comparison(state)
        self.assertIn("incomplete-legacy-opportunity-history",
                      blocked["legacyHistoryCaveats"])
        self.assertFalse(blocked["descriptiveReviewReady"])
        flag=next(x for x in blocked["accounts"]
                  if x["profile"]=="ema_fixedatr1000")
        self.assertFalse(flag["opportunityHistoryComplete"])
        self.assertEqual(flag["opportunityHistoryEvidenceBasis"],
                         "explicit-incomplete-or-invalid")

    def test_ema_legacy_gap_or_unknown_epoch_never_grants_history(self):
        state=paper.seed(NOW)
        for name in paper.NEW_EMA_COMPARISON_PROFILES:
            del state["accounts"][name]["opportunityHistoryComplete"]
        arm=state["accounts"]["ema_adaptiveatr1000"]
        arm["priorEpochs"]=1
        arm["epoch"]=2
        result=paper.ema_distance_comparison(state)
        self.assertIn("incomplete-legacy-opportunity-history",
                      result["legacyHistoryCaveats"])
        self.assertIn("legacy-epoch-restart",result["legacyHistoryCaveats"])
        self.assertFalse(result["descriptiveReviewReady"])
        arm["priorEpochs"]=None
        arm["epoch"]=None
        missing=paper.ema_distance_comparison(state)
        self.assertIn("incomplete-legacy-opportunity-history",
                      missing["legacyHistoryCaveats"])
        self.assertFalse(missing["descriptiveReviewReady"])


    def test_optional_ema_forward_report_failure_never_blocks_model_trades(self):
        from unittest.mock import patch
        bundle,market=fixture("LONG")
        with patch.object(paper, "_track_forward_ema_review",
                          side_effect=RuntimeError("SECRET-INVALID-EVIDENCE")):
            out=paper.advance(paper.seed(NOW-120000),bundle,market,NOW)
        self.assertEqual(out["accounts"]["early800"]["entries"],1)
        self.assertEqual(out["accounts"]["flex1000"]["entries"],1)
        self.assertEqual(out["emaForwardAuditError"],
                         "optional-forward-review-unavailable")
        class Conn:
            def execute(self,*args):return self
            def fetchone(self):return (out,)
        r=paper.report(Conn())
        self.assertEqual(r["emaDistanceComparison"]["status"],
                         "unavailable-forward-audit-error")
        self.assertFalse(r["emaDistanceComparison"]["strategyWinnerConfirmed"])
        self.assertNotIn("SECRET-INVALID-EVIDENCE",json.dumps(r))


    def test_forward_tracker_epoch_mismatch_fail_closed_not_legacy_evidence(self):
        state=paper.seed(NOW)
        for name in paper.NEW_EMA_COMPARISON_PROFILES:
            a=state["accounts"][name]
            a.update(entries=30,exits=30,opportunities=30,wins=10,losses=20)
            a["emaForwardReview"]=dict(
                version=paper.EMA_FORWARD_VALIDATION_VERSION,
                startedAt=NOW+MINUTE,baselineExits=0,startEpoch=1,
                qualifiedClosedCases=30,excludedClosedCases=0,
                qualifiedModelNetEur=-80.0,startBalanceEur=1000.,
                interrupted=False,modelOnly=True,realOrders=False,
                productProfitVerified=False)
        self.assertTrue(paper.ema_distance_comparison(state)["descriptiveReviewReady"])
        corrupt=state["accounts"]["ema_fixedatr1000"]
        corrupt["epoch"]=2
        result=paper.ema_distance_comparison(state)
        self.assertFalse(result["descriptiveReviewReady"])
        self.assertIn("forward-validation-not-started",result["reasonCodes"])
        self.assertNotIn("different-forward-start-balances",
                         result["legacyHistoryCaveats"])


    def test_inconclusive_gap_preserves_both_original_clocks_in_archive(self):
        bundle,market=fixture("LONG")
        entered=paper.advance(paper.seed(NOW-2*MINUTE),bundle,market,NOW)
        missing=paper.advance(entered,next_spot(bundle,NOW+99000,
                    bundle["spots"]["xaus"]+20.),market,NOW+100000)
        arm=missing["accounts"]["ema_fixedpct1000"]
        ev=arm["position"]["gapObservation"]
        self.assertTrue(arm["position"]["unresolved"])
        self.assertEqual(ev["workerObservationGapMs"],100000)
        self.assertEqual(ev["originalSpotSourceGapMs"],99000)
        self.assertEqual(ev["causeCodes"],[
            "worker-observation-gap-over-90s",
            "original-spot-clock-gap-over-90s"])
        self.assertFalse(ev["outcomeVerified"])
        self.assertFalse(ev["reconstructedExit"])
        recovered=paper.advance(missing,next_spot(bundle,NOW+110000,
                  bundle["spots"]["xaus"]+20.),market,NOW+111000)
        archived=recovered["accounts"]["ema_fixedpct1000"]["archivedRecent"][-1]
        self.assertEqual(archived["gapObservation"],ev)
        self.assertFalse(archived["outcomeVerified"])
        self.assertEqual(recovered["accounts"]["ema_fixedpct1000"]["exits"],0)
        self.assertEqual(recovered["accounts"]["ema_fixedpct1000"]["balanceEur"],1000)

    def test_original_spot_gap_classified_without_worker_delay(self):
        bundle,market=fixture("LONG")
        entered=paper.advance(paper.seed(NOW-2*MINUTE),bundle,market,NOW)
        a=entered["accounts"]["ema_fixedpct1000"]
        self.assertIsNotNone(a["position"])
        # A real intermediate worker tick: the worker is on time while the
        # original source clock has not advanced.
        heartbeat=paper.advance(entered,bundle,market,NOW+60000)
        changed=paper.advance(heartbeat,next_spot(bundle,NOW+99000,
                   bundle["spots"]["xaus"]+.1),market,NOW+100000)
        arm=changed["accounts"]["ema_fixedpct1000"]
        evidence=arm["position"]["gapObservation"]
        self.assertEqual(evidence["workerObservationGapMs"],40000)
        self.assertEqual(evidence["originalSpotSourceGapMs"],99000)
        self.assertEqual(evidence["causeCodes"],
                         ["original-spot-clock-gap-over-90s"])
        self.assertEqual(arm["exits"],0)
        self.assertTrue(arm["position"]["unresolved"])

    def test_exact_90s_source_gap_with_live_worker_is_not_worker_outage(self):
        bundle,market=fixture("LONG")
        entered=paper.advance(paper.seed(NOW-2*MINUTE),bundle,market,NOW)
        heartbeat=paper.advance(entered,bundle,market,NOW+60000)
        changed=paper.advance(heartbeat,next_spot(bundle,NOW+90000,
                    bundle["spots"]["xaus"]+.1),market,NOW+95000)
        arm=changed["accounts"]["ema_fixedpct1000"]
        self.assertFalse(arm["position"].get("unresolved",False))
        self.assertEqual(arm["inconclusive"],0)
        self.assertEqual(arm["lastWait"],"model-position-open")

    def test_invalid_spot_gap_records_no_fabricated_price(self):
        bundle,market=fixture("LONG")
        entered=paper.advance(paper.seed(NOW-2*MINUTE),bundle,market,NOW)
        invalid=copy.deepcopy(bundle)
        invalid["spots"]["spot_price_as_of"]=datetime.fromtimestamp(
            (NOW-120000)/1000,timezone.utc).isoformat()
        changed=paper.advance(entered,invalid,market,NOW+100000)
        arm=changed["accounts"]["ema_fixedpct1000"]
        ev=arm["position"]["gapObservation"]
        self.assertIn("original-spot-not-fresh-or-unverified",ev["causeCodes"])
        self.assertIsNone(ev["nextOriginalSpotAt"])
        self.assertIsNone(ev["originalSpotSourceGapMs"])
        self.assertEqual(arm["exits"],0)
        self.assertEqual(arm["balanceEur"],1000)
        class Conn:
            def execute(self,*args): return self
            def fetchone(self):return (changed,)
        report=paper.report(Conn())
        row=next(x for x in report["accounts"]
                 if x["profile"]=="ema_fixedpct1000")
        self.assertEqual(row["currentUnresolvedGapObservation"],ev)
        self.assertFalse(row["brokerFillVerified"])



@unittest.skipUnless(os.environ.get("BOB_TEST_DATABASE_URL"), "CI PostgreSQL integration")
class PaperStatePersistenceTests(unittest.TestCase):
    def test_repeated_state_keeps_row_version_and_changed_state_is_saved(self):
        import psycopg
        with psycopg.connect(os.environ["BOB_TEST_DATABASE_URL"]) as db:
            db.execute("CREATE TEMP TABLE bob_independent_intraday_paper "
                       "(id TEXT PRIMARY KEY, payload JSONB NOT NULL)")
            def snapshot():
                return db.execute("SELECT ctid::text, payload FROM bob_independent_intraday_paper "
                                  "WHERE id=%s", (paper.VERSION,)).fetchone()

            original = {"balance": 1000, "events": []}
            reordered = {"events": [], "balance": 1000}
            changed = {"events": ["closed"], "balance": 1012}
            with patch.object(paper, "advance", side_effect=[original, reordered, changed]):
                paper.tick(db, {}, {}, NOW)
                first = snapshot()
                paper.tick(db, {}, {}, NOW)
                self.assertEqual(snapshot(), first)
                paper.tick(db, {}, {}, NOW)
                final = snapshot()
            self.assertEqual(first[1], original)
            self.assertEqual(final[1], changed)
            self.assertNotEqual(first[0], final[0])


if __name__=="__main__":
    unittest.main()
