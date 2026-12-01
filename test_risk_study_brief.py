"""Bounded read-only evidence projection; no database requests."""
import unittest
import bob_diagnostics as diagnostics


class RiskStudyBriefTests(unittest.TestCase):
    def test_keeps_observed_results_and_does_not_invent_missing_counts(self):
        source={"riskBudgetStudy":{"status":"collecting","checkedAt":123,
            "arms":[{"arm":"control3","closed":6,"unknown":0,
                     "knownNetAcrossIsolatedEpochsEur":-32.437},
                    {"arm":"researchOnly","closed":10}],
            "positionSizing":{"status":"collecting","pairedClosed":7,
                "arms":[{"arm":"half","netEur":-22.89}]},
            "costImprovement":{"status":"awaiting-first-eligible-entry","closed":0}}}
        brief=diagnostics.risk_study_brief(source)
        self.assertEqual(brief["checkedAt"],123)
        self.assertEqual(brief["arms"][0]["unknown"],0)
        self.assertNotIn("unknown",brief["arms"][1])
        self.assertEqual(brief["positionSizing"]["pairedClosed"],7)
        self.assertEqual(brief["costImprovement"]["closed"],0)
        self.assertEqual(brief["dailyEvidence"]["status"],"unavailable")
        self.assertFalse(brief["realOrders"])
        self.assertFalse(brief["strategyWinnerConfirmed"])

    def test_large_detail_cannot_displace_compact_risk_evidence(self):
        source={"status":"observed","largeDetail":"x"*20000,
                "riskBudgetStudy":{"status":"collecting","checkedAt":123,
                    "arms":[{"arm":"control3","closed":6}]}}
        full={"areas":{"independentIntradayPaper":source},"readOnly":True}
        focus=diagnostics.focused_report(full,"simulation")
        small=diagnostics.bounded_report(focus,5000)
        self.assertEqual(small["areas"]["riskStudyBrief"]["arms"][0]["closed"],6)
        self.assertEqual(small["areas"]["independentIntradayPaper"]["reason"],
                         "omitted-response-size-limit")
        self.assertEqual(small["areas"]["riskStudyBrief"]["checkedAt"],123)

    def test_no_new_evidence_from_absent_source(self):
        self.assertIsNone(diagnostics.risk_study_brief({"status":"unavailable"}))
        source={"riskBudgetStudy":{"status":"unavailable-optional-study-error",
                 "arms":[{"arm":"control3","closed":"6"},{"arm":"control3","closed":1}]}}
        brief=diagnostics.risk_study_brief(source)
        self.assertEqual(brief["status"],"unavailable-optional-study-error")
        self.assertEqual(brief["arms"],[])


if __name__=="__main__":
    unittest.main()
