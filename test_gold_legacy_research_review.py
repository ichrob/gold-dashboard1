import unittest
from contextlib import nullcontext
from types import SimpleNamespace
from unittest.mock import patch
import gold_legacy_research_review as review


class ReviewTest(unittest.TestCase):
    def test_preserves_unknown_and_open_positions(self):
        result=review.review({
            "paperProfitEvidence":{"rows":[
                {"profile":"same","status":"completed","modelProfitEur":5},
                {"profile":"running","status":"running","modelProfitEur":0}]},
            "simulationRuntimeBrief":{"profilesObserved":2},
            "independentIntradayPaper":{"accounts":[
                {"profile":"same","positionOpen":True,
                 "knownClosedNetSumAcrossIndependentEpochsEur":-10,"inconclusive":2}]}},
            observed_at="2026-11-25T07:38:00+00:00")
        a,b,c=result["rows"]
        self.assertTrue(result["regularCoverageComplete"])
        self.assertIsNone(a["openVirtualPosition"])
        self.assertIsNone(b["closedModelNetEur"])
        self.assertEqual(c["closedModelNetEur"],-10)
        self.assertEqual(c["unknownOutcomes"],2)
        self.assertEqual(c["recommendation"],"keep_monitoring_open_virtual_position")
        self.assertTrue(all(not row["stopAuthorized"] for row in result["rows"]))
        self.assertFalse(result["retirementPerformed"])

    def test_transition_preflight_distinguishes_open_unknown_and_unique(self):
        base={"profile":"trend800nov","status":"running","startAt":1,
              "endAt":3,"checkedAt":2,"initialCapitalEur":800,
              "realizedModelProfitEur":0,"exampleCostsDebitedEur":0}
        for position,missing in ((True,"unsettled_case_reconciliation"),
                                 (None,"open_case_evidence")):
            p=review.transition_preflight("regular",base,position)
            self.assertIn(missing,p["missing"])
            self.assertIn("central_scope_equivalence",p["missing"])
            self.assertIn("central_daily_report_live_acceptance",p["missing"])
            self.assertFalse(p["ready"])
        closed=review.transition_preflight("regular",base,False)
        self.assertNotIn("open_case_evidence",closed["missing"])
        self.assertNotIn("capital_cost_evidence",closed["missing"])
        self.assertFalse(closed["ready"])
        self.assertEqual(review.transition_preflight("regular",
            dict(base,profile="early5m1000nov"),False)["state"],
            "retain_unique_or_non_candidate")
        self.assertEqual(review.transition_preflight("independent",base,False)["state"],
            "retain_unique_or_non_candidate")
        self.assertIn("capital_cost_evidence",
            review.transition_preflight("regular",dict(base,exampleCostsDebitedEur=None),False)["missing"])

    def test_transition_checklist_is_visible_without_authorization(self):
        import gold_research_page
        result=review.review({"paperProfitEvidence":{"rows":[
            {"profile":"trend800nov","status":"running","positionOpen":True}]}},
            observed_at="2026-11-26")
        page=gold_research_page.render({"enabled":False,"legacyReview":result}).decode()
        self.assertIn("Originalarchiv und Wiederherstellung",page)
        self.assertIn("Offenen Fall abschließen",page)
        self.assertIn("Keine Stilllegung freigegeben",page)
        self.assertFalse(result["rows"][0]["stopAuthorized"])

    def test_incomplete_inventory(self):
        result=review.review({"simulationRuntimeBrief":{"profilesObserved":15}},
                             observed_at="2026-11-25T07:38:00+00:00")
        self.assertFalse(result["regularCoverageComplete"])
        self.assertFalse(result["fullHistoryVerified"])

    def test_duplicates_rejected(self):
        with self.assertRaises(ValueError):
            review.review({"paperProfitEvidence":{"rows":[{"profile":"a"},{"profile":"a"}]}},
                          observed_at="2026-11-25T07:38:00+00:00")

    def test_fixed_control_projection_with_position_evidence(self):
        import paper_portfolios
        import independent_intraday_paper
        class Conn:
            def __init__(self):
                self.calls=[]
            def execute(self,sql,params=None):
                self.calls.append((sql,params))
                return SimpleNamespace(fetchall=lambda:[
                    ("conservative",{"status":"completed","initialCapital":100,
                      "cash":80,"equity":80,"totalProfit":-20,
                      "realizedProfit":-20,"costsDebitedEur":4},False),
                    ("trend800nov",{"status":"running","initialCapital":800},True)])
            def transaction(self):
                return nullcontext()
        conn=Conn()
        with patch.object(independent_intraday_paper,"report",return_value={
                "status":"observed","accounts":[]}):
            result=review.read_controls(conn,observed_at="2026-11-25T07:38:00+00:00")
        by={a["profile"]:a for a in result["rows"]}
        self.assertEqual(conn.calls[0][1],tuple(paper_portfolios.POLICIES))
        self.assertIn("EXISTS(SELECT 1",conn.calls[0][0])
        self.assertEqual(by["conservative"]["closedModelNetEur"],-20)
        self.assertEqual(by["conservative"]["recommendation"],"archive_summary_candidate")
        self.assertEqual(by["trend800nov"]["recommendation"],"keep_monitoring_open_virtual_position")
        self.assertIsNone(by["normal1000nov"]["openVirtualPosition"])
        self.assertFalse(result["regularCoverageComplete"])
        self.assertTrue(all(not a["stopAuthorized"] for a in result["rows"]))

    def test_mobile_legacy_view_even_when_disabled(self):
        import gold_research_page
        rendered=gold_research_page.render({"enabled":False,"legacyReview":{
            "observedAt":"2026-11-25","rows":[{"family":"regular",
                "profile":"<script>x</script>","openVirtualPosition":None,
                "closedModelNetEur":-20,"recommendation":"position_evidence_required"}]}}).decode()
        self.assertIn("Bestehende Simulationen",rendered)
        self.assertIn("Unbekannt",rendered)
        self.assertIn("-20,00 €",rendered)
        self.assertNotIn("<script>",rendered)

    def test_risk_study_projection_keeps_unknown_values_and_actual_sizing(self):
        p=review.risk_study_projection({"riskBudgetStudy":{
            "status":"collecting","checkedAt":1795606398866,
            "arms":[{"arm":"control3","closed":6,"knownNetAcrossIsolatedEpochsEur":-32.44}],
            "positionSizing":{"status":"collecting","pairedClosed":7,"unknown":0,
                "arms":[{"arm":"half","netEur":-22.89,"averageAllocationEur":221.52}]},
            "dailyEvidence":{"status":"observed","current":{"day":"2026-11-25",
                "gapsOver90s":1,"arms":{"researchOnly":{"closed":2,"netEur":-5}}}}}})
        self.assertEqual(p["arms"][0]["closed"],6)
        self.assertIsNone(p["arms"][0]["unknown"])
        self.assertEqual(p["positionSizing"]["pairedClosed"],7)
        self.assertEqual(p["positionSizing"]["arms"][0]["netEur"],-22.89)
        self.assertEqual(p["daily"]["current"]["arms"][0]["closed"],2)
        self.assertFalse(p["realOrders"])
        self.assertFalse(p["strategyWinnerConfirmed"])
        missing=review.risk_study_projection({})
        self.assertEqual(missing["status"],"unavailable")
        self.assertIsNone(missing["positionSizing"]["pairedClosed"])
        self.assertEqual(missing["arms"],[])

    def test_risk_results_render_in_existing_research_center(self):
        import gold_research_page
        p=review.risk_study_projection({"riskBudgetStudy":{"status":"collecting",
            "arms":[{"arm":"control3","closed":6,"unknown":0,"knownNetAcrossIsolatedEpochsEur":-32.44}],
            "positionSizing":{"status":"collecting","pairedClosed":7,"unknown":0,
                "arms":[{"arm":"half","netEur":-22.89}]},
            "dailyEvidence":{"status":"observed","current":{"day":"2026-11-25",
                "arms":{"researchOnly":{"closed":2,"netEur":-5}}}}}})
        page=gold_research_page.render({"enabled":False,"legacyReview":{
            "rows":[],"riskStudy":p}}).decode()
        for label in ("Risikobudget und Positionsgröße","-32,44 €","-22,89 €",
                      "0,5 % Risiko","Vergleichbare Abschlüsse: 7","Tagesauswertung"):
            self.assertIn(label,page)
        self.assertIn("keine automatische Strategiefreigabe",page)

    def test_research_center_cost_comparison_and_durable_day_totals(self):
        import gold_research_page
        p=review.risk_study_projection({"riskBudgetStudy":{"status":"collecting",
            "costImprovement":{"status":"collecting","closed":3,"unknown":0,
                "baselineNetEur":-12.5,"entryFilterNetEur":0,
                "profitProtectionNetEur":-5,"combinedNetEur":0},
            "dailyEvidence":{"status":"observed","previousObservedDayTotals":{
                "observedDays":9,"gapsOver90s":1,
                "arms":{"researchOnly":{"closed":12,"netEur":-59.28}}}}}})
        self.assertEqual(p["costImprovement"]["closed"],3)
        self.assertEqual(p["daily"]["previousObservedDayTotals"]["observedDays"],9)
        page=gold_research_page.render({"enabled":False,"legacyReview":{
            "rows":[],"riskStudy":p}}).decode()
        for label in ("Kostenbereinigter Einstieg und Gewinnsicherung",
                      "Vergleichbare Abschlüsse: 3","-12,50 €",
                      "Dauerhafte Zusammenfassung früherer Beobachtungstage",
                      "Erfasste Tage: 9","-59,28 €"):
            self.assertIn(label,page)
        self.assertIn("keine vollständige Historie oder Löschfreigabe",page)

    def test_cost_comparison_without_closures_not_shown_as_success(self):
        import gold_research_page
        p=review.risk_study_projection({"riskBudgetStudy":{
            "status":"collecting","costImprovement":{
                "status":"awaiting-first-eligible-entry","closed":0}}})
        page=gold_research_page.risk_section(p)
        self.assertIn("Noch keine vergleichbaren Abschlüsse",page)
        self.assertNotIn("Kostenfilter</td>",page)
        self.assertIsNone(p["costImprovement"]["baselineNetEur"])


if __name__=="__main__":
    unittest.main()
