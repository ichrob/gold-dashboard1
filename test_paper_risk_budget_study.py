"""Risk-budget comparisons are spot-proxy research, never orders."""
import unittest
import copy
from datetime import datetime, timezone
from unittest.mock import patch
from zoneinfo import ZoneInfo

import independent_intraday_paper as paper

NOW=int(datetime(2026,11,25,10,0,tzinfo=timezone.utc).timestamp()*1000)
DAY=datetime.fromtimestamp(NOW/1000,ZoneInfo("Europe/Zurich")).date().isoformat()


def previous(loss):
    study=dict(version=paper.RISK_STUDY_VERSION,startedAt=NOW-120000,
               checkedAt=None,arms={n:paper._risk_study_seed(NOW-120000)
                                   for n in paper.RISK_STUDY_CAPS})
    for state in study["arms"].values():
        a=state["accounts"]["flex1000"]
        a.update(day=DAY,dayOpeningEur=1000.,dayRealizedEur=-loss,
                 balanceEur=1000.-loss,markedEquityEur=1000.-loss)
    return study


def advance(study, now=NOW, spot=3600., valid=True, side="LONG", signal_at=NOW):
    price=dict(available=valid,estimated=False,at=now,price=spot)
    signal=dict(direction=side,closedAt=signal_at,
                signalKind="original-1m-follow-through",atr=4.,
                referenceClose=3600.)
    with patch.object(paper.timing,"source",return_value=price), \
         patch.object(paper,"_signals",return_value=(signal,None)):
        return paper._advance_risk_study(study,{},{"direction":"NEUTRAL"},now)


def account(study,name):
    return study["arms"][name]["accounts"]["flex1000"]


class RiskStudyTests(unittest.TestCase):
    def test_cap_thresholds_and_fixed_sizing(self):
        for loss,allowed in ((0,(True,True,True)),
                             (30,(False,True,True)),
                             (50,(False,False,True))):
            for side in ("LONG","SHORT"):
                with self.subTest(loss=loss,side=side):
                    old=previous(loss)
                    snapshot=copy.deepcopy(old)
                    study=advance(old,side=side)
                    self.assertEqual(old,snapshot)
                    positions=[account(study,n)["position"] for n in paper.RISK_STUDY_CAPS]
                    self.assertEqual(tuple(p is not None for p in positions),allowed)
                    allocs=[p["allocatedEur"] for p in positions if p]
                    self.assertTrue(all(x==allocs[0] for x in allocs))
                    for p in filter(None,positions):
                        self.assertFalse(p["realOrders"])
                        self.assertLessEqual(p["allocatedEur"]*(paper.VARIABLE_ROUND_TRIP_COST
                            +paper.LEVERAGE_PROXY*p["risk"]/p["entrySpot"])
                            +paper.FIXED_ROUND_TRIP_COST_EUR,10.000001)

    def test_blocked_signal_counted_once_and_matched_exit_measured(self):
        study=advance(previous(50))
        self.assertEqual(study["arms"]["control3"]["uniqueDailyCapBlocked"],1)
        self.assertEqual(study["arms"]["extended5"]["uniqueDailyCapBlocked"],1)
        study=advance(study,NOW+30000,3600.)
        self.assertEqual(study["arms"]["control3"]["uniqueDailyCapBlocked"],1)
        self.assertEqual(paper._risk_study_report(study)["researchAfterCapMatchedClosures"],{})
        study=advance(study,NOW+60000,3610.)
        report=paper._risk_study_report(study)
        for name in ("control3","extended5"):
            evidence=report["researchAfterCapMatchedClosures"][name]
            self.assertEqual(evidence["closed"],1)
            self.assertGreater(evidence["netEur"],0)
        self.assertFalse(report["continuousFundedAccount"])
        self.assertFalse(report["strategyWinnerConfirmed"])
        self.assertFalse(report["automaticPolicyChanges"])

    def test_gap_quarantines_unknown_outcome_without_intraday_reset(self):
        study=advance(previous(50))
        study=advance(study,NOW+120000,3610.)
        a=account(study,"researchOnly")
        self.assertTrue(a["position"]["unresolved"])
        self.assertEqual(a["inconclusive"],1)
        self.assertEqual(a["exits"],0)
        study=advance(study,NOW+150000,3610.)
        a=account(study,"researchOnly")
        self.assertEqual(a["epoch"],1)
        self.assertEqual(a["lastWait"],"research-gap-quarantine")
        self.assertEqual(a["balanceEur"],950.)
        self.assertEqual(paper._risk_study_report(study)["researchAfterCapMatchedClosures"],{})

    def test_no_fresh_source_no_entry_and_initial_tick_not_backfilled(self):
        study=advance(previous(0),valid=False)
        self.assertTrue(all(account(study,n)["position"] is None for n in paper.RISK_STUDY_CAPS))
        study=advance(None)
        self.assertTrue(all(account(study,n)["position"] is None for n in paper.RISK_STUDY_CAPS))
        self.assertEqual(paper.DAILY_LOSS_CAP,.03)
        self.assertEqual(len(paper.PROFILES),5)

    def test_loss_learning_cost_and_profit_protection(self):
        study=advance(previous(0))
        study=advance(study,NOW+30000,3605.)
        study=advance(study,NOW+60000,3600.)
        report=paper._risk_study_report(study)
        for row in report["arms"]:
            evidence=row["lossLearning"]
            self.assertEqual(evidence["closed"],1)
            self.assertEqual(evidence["losses"],1)
            self.assertEqual(evidence["lossAfterFavorableMove"],1)
            self.assertEqual(evidence["excursionCoveredClosures"],1)
            self.assertIn("compare-cost-aware-profit-protection",evidence["researchHypotheses"])
            self.assertFalse(evidence["causalConclusion"])
            self.assertTrue(evidence["coverageComplete"])

    def test_cost_and_stop_overshoot_classification(self):
        state={}
        p=dict(direction="LONG",entrySpot=3600.,allocatedEur=300.,risk=4.8)
        paper._record_risk_loss_evidence(state,p,paper._model_net(p,3601.),
                                       3601.,"no-progress-observed",NOW)
        paper._record_risk_loss_evidence(state,p,paper._model_net(p,3590.),
                                       3590.,"stop-observed",NOW+60000)
        report=paper._risk_loss_report(state,3)
        self.assertEqual(report["closed"],2)
        self.assertEqual(report["costTurnedGrossGainIntoLoss"],1)
        self.assertEqual(report["observedStopRiskExceeded"],1)
        self.assertEqual(report["excursionCoveredClosures"],0)
        self.assertFalse(report["coverageComplete"])
        self.assertEqual(report["byExit"]["stop-observed"]["losses"],1)
        self.assertIn("compare-cost-aware-entry-threshold",report["researchHypotheses"])
        self.assertIn("review-stop-overshoot-and-position-sizing",report["researchHypotheses"])

    def test_ongoing_worker_ticks_do_not_hide_stale_quote_gap(self):
        study=advance(previous(0))
        for seconds in (30,60,100):
            study=advance(study,NOW+seconds*1000,valid=False)
        for name in paper.RISK_STUDY_CAPS:
            a=account(study,name)
            self.assertTrue(a["position"]["unresolved"])
            self.assertEqual(a["inconclusive"],1)
            self.assertEqual(a["exits"],0)
            self.assertEqual(paper._risk_study_report(study)["arms"][0]["lossLearning"]["closed"],0)

    def test_paired_sizing_same_path_and_costs(self):
        for side,spot in (("LONG",3610.),("SHORT",3590.)):
            with self.subTest(side=side):
                study=advance(previous(0),side=side)
                p=account(study,"researchOnly")["position"]
                amounts=p["pairedSizingAllocations"]
                self.assertLess(amounts["half"],amounts["threeQuarter"])
                self.assertLess(amounts["threeQuarter"],amounts["control"])
                self.assertAlmostEqual(amounts["control"],p["allocatedEur"])
                study=advance(study,NOW+60000,spot,side=side)
                report=paper._risk_study_report(study)["positionSizing"]
                self.assertEqual(report["pairedEntries"],1)
                self.assertEqual(report["pairedClosed"],1)
                self.assertEqual(report["pending"],0)
                for row in report["arms"]:
                    allocation=amounts[row["arm"]]
                    expected=paper._model_net(dict(p,allocatedEur=allocation),spot)
                    self.assertAlmostEqual(row["netEur"],expected,places=3)
                    self.assertEqual(row["wins"]+row["losses"]+row["flat"],1)
                self.assertFalse(report["strategyWinnerConfirmed"])
                self.assertFalse(report["automaticPolicyChanges"])

    def test_paired_sizing_unknown_gap_not_priced(self):
        study=advance(previous(0))
        study=advance(study,NOW+120000,3610.)
        study=advance(study,NOW+150000,3610.)
        report=paper._risk_study_report(study)["positionSizing"]
        self.assertEqual(report["pairedEntries"],1)
        self.assertEqual(report["pairedClosed"],0)
        self.assertEqual(report["unknown"],1)
        self.assertEqual(report["pending"],0)
        self.assertTrue(all(r["averageAllocationEur"] is None for r in report["arms"]))

    def test_sizing_minimum_allocation_and_planned_risk(self):
        state={}
        p=dict(entrySpot=100.,risk=100.)
        paper._sizing_entry(state,p,NOW)
        self.assertNotIn("pairedSizingAllocations",p)
        report=paper._sizing_report(state["pairedSizing"])
        self.assertEqual(report["excludedMinimumAllocation"],1)
        self.assertEqual(report["pairedEntries"],0)
        for name,allocation in paper._sizing_allocations(3600.,4.8).items():
            self.assertLessEqual(allocation,500.)
            planned=allocation*(paper.VARIABLE_ROUND_TRIP_COST
                +paper.LEVERAGE_PROXY*4.8/3600.)+paper.FIXED_ROUND_TRIP_COST_EUR
            self.assertLessEqual(planned,1000*paper.SIZING_STUDY_RISKS[name]+1e-7)
        self.assertEqual(paper.DAILY_LOSS_CAP,.03)
        self.assertEqual(paper.RISK_BUDGET,.01)

    def test_daily_evidence_starts_at_instrumentation_and_records_closures(self):
        old=previous(15)
        # Legacy P/L must not appear as a newly observed daily loss.
        study=advance(old)
        report=paper._risk_study_report(study)["dailyEvidence"]
        self.assertEqual(report["current"]["arms"]["researchOnly"]["entries"],1)
        self.assertEqual(report["current"]["arms"]["researchOnly"]["netEur"],0)
        study=advance(study,NOW+60000,3610.)
        current=paper._risk_study_report(study)["dailyEvidence"]["current"]
        self.assertEqual(current["arms"]["researchOnly"]["closed"],1)
        self.assertEqual(current["arms"]["researchOnly"]["instrumentedClosures"],1)
        self.assertGreater(current["arms"]["researchOnly"]["netEur"],0)
        self.assertNotIn("baseline",current)
        self.assertEqual(current["checks"],2)

    def test_daily_evidence_rollover_does_not_invent_missing_days(self):
        study=advance(previous(0))
        study=advance(study,NOW+120000,valid=False)
        today=paper._risk_study_report(study)["dailyEvidence"]["current"]
        self.assertEqual(today["gapsOver90s"],1)
        self.assertEqual(today["arms"]["researchOnly"]["unknown"],1)
        self.assertEqual(today["arms"]["researchOnly"]["closed"],0)
        later=NOW+2*86400000
        study=advance(study,later,valid=False,signal_at=later)
        report=paper._risk_study_report(study)["dailyEvidence"]
        self.assertEqual(len(report["recent"]),1)
        self.assertEqual(report["recent"][0]["day"],today["day"])
        self.assertEqual(report["current"]["arms"]["researchOnly"]["unknown"],0)
        self.assertFalse(report["fullDayCoverageVerified"])

    def test_daily_evidence_retention_is_bounded(self):
        study=advance(previous(0),valid=False)
        for d in range(1,12):
            study=advance(study,NOW+d*86400000,valid=False)
        report=paper._risk_study_report(study)["dailyEvidence"]
        self.assertEqual(len(report["recent"]),paper.RISK_DAILY_RETAINED)
        self.assertFalse(report["automaticPolicyChanges"])
        self.assertFalse(report["realOrders"])

    def test_cost_filter_and_protection_use_same_original_path(self):
        for side,sign in (("LONG",1),("SHORT",-1)):
            with self.subTest(side=side):
                study=advance(previous(0),side=side)
                p=account(study,"researchOnly")["position"]
                self.assertFalse(p["costImprovement"]["admitted"])
                self.assertNotIn("costImprovement",account(study,"control3")["position"])
                original=copy.deepcopy(p)
                study=advance(study,NOW+30000,3600.+sign*8.2,side=side)
                self.assertTrue(account(study,"researchOnly")["position"]["costImprovement"]["armed"])
                study=advance(study,NOW+60000,3600.+sign*7.5,side=side)
                self.assertIsNotNone(account(study,"researchOnly")["position"])
                study=advance(study,NOW+90000,3600.,side=side)
                r=paper._risk_study_report(study)["costImprovement"]
                self.assertEqual(r["closed"],1)
                self.assertEqual(r["filteredClosed"],1)
                self.assertEqual(r["entryFilterNetEur"],0.)
                self.assertEqual(r["combinedNetEur"],0.)
                self.assertEqual(r["earlierProtectedExit"],1)
                self.assertAlmostEqual(r["baselineNetEur"],paper._model_net(original,3600.),places=3)
                self.assertAlmostEqual(r["profitProtectionNetEur"],
                    paper._model_net(original,3600.+sign*7.5),places=3)
                self.assertEqual(r["improvedProtection"],1)
                self.assertFalse(r["automaticPolicyChanges"])

    def test_cost_hypothesis_gap_is_unknown_even_for_filtered_signal(self):
        study=advance(previous(0))
        study=advance(study,NOW+120000,valid=False)
        study=advance(study,NOW+150000,valid=False)
        r=paper._risk_study_report(study)["costImprovement"]
        self.assertEqual(r["unknown"],1)
        self.assertEqual(r["closed"],0)
        self.assertEqual(r["pending"],0)
        self.assertEqual(r["filteredClosed"],0)
        self.assertFalse(r["strategyWinnerConfirmed"])

    def test_cost_filter_can_accept_and_retains_actual_costs(self):
        state={}
        p=dict(entrySpot=3600.,risk=40.,target=3672.,allocatedEur=150.,
               direction="LONG")
        paper._cost_improvement_entry(state,p,NOW)
        self.assertTrue(p["costImprovement"]["admitted"])
        net=paper._model_net(p,3672.)
        paper._cost_improvement_close(state,p,net,NOW+60000)
        r=paper._cost_improvement_report(state["costImprovement"])
        self.assertAlmostEqual(r["entryFilterNetEur"],net,places=3)
        self.assertEqual(r["filteredClosed"],0)
        self.assertEqual(paper.DAILY_LOSS_CAP,.03)

    def test_daily_learning_rollup_retains_expired_day_and_no_double_count(self):
        study=advance(previous(0))
        study=advance(study,NOW+60000,3610.)
        first=paper._risk_study_report(study)["dailyEvidence"]["current"]
        expected=first["arms"]["researchOnly"]["netEur"]
        self.assertGreater(expected,0)
        for d in range(1,12):
            study=advance(study,NOW+d*86400000,valid=False)
        daily=paper._risk_study_report(study)["dailyEvidence"]
        old=daily["olderObservedRollup"]
        totals=daily["previousObservedDayTotals"]
        self.assertEqual(old["observedDays"],4)
        self.assertEqual(old["firstDay"],first["day"])
        self.assertEqual(old["arms"]["researchOnly"]["closed"],1)
        self.assertAlmostEqual(old["arms"]["researchOnly"]["netEur"],expected)
        self.assertEqual(totals["observedDays"],11)
        self.assertEqual(totals["arms"]["researchOnly"]["positiveNetDays"],1)
        self.assertEqual(totals["arms"]["researchOnly"]["closed"],1)
        self.assertFalse(daily["olderMissingDaysReconstructed"])
        self.assertFalse(daily["originalDeletionAuthorized"])
        repeated=advance(study,NOW+11*86400000,valid=False)
        self.assertEqual(paper._risk_study_report(repeated)["dailyEvidence"],daily)

    def test_daily_rollup_rejects_duplicate_day(self):
        study=advance(previous(0))
        row=study["dailyEvidence"]["current"]
        with self.assertRaises(ValueError):
            paper._rollup_daily_risk(None,[row,row])


if __name__=="__main__":
    unittest.main()
