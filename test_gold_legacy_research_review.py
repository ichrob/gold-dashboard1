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


if __name__=="__main__":
    unittest.main()
