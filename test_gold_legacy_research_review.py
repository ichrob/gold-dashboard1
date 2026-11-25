import unittest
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


if __name__=="__main__":
    unittest.main()
