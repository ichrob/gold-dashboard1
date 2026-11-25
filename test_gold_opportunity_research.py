import unittest
from unittest.mock import patch
import gold_opportunity_research as audit
from test_gold_intraday_research import bars


class OpportunityTest(unittest.TestCase):
    def test_paired_accounting(self):
        raw=bars(420)
        # Force a known decision opportunity, not a market performance claim.
        with patch.object(audit.lab,"signal",return_value=1):
            report=audit.audit(raw,hold=5)
        self.assertGreater(report["candidates"],0)
        for cost,arms in report["costs"].items():
            for arm in arms.values():
                self.assertEqual(arm["accepted"]["cases"]+arm["rejected"]["cases"]
                                 +arm["unknownAccepted"]+arm["unknownRejected"],
                                 report["candidates"])
                self.assertEqual(arm["missedProfitable"],arm["rejected"]["positive"])
                self.assertEqual(arm["avoidedLosses"],arm["rejected"]["negative"])
            self.assertEqual(arms["neither"]["rejected"]["cases"],0)
        self.assertFalse(report["productNetValidated"])

    def test_unknown_never_scored(self):
        with patch.object(audit.lab,"signal",return_value=-1), patch.object(
                audit.lab,"outcome",return_value=None):
            report=audit.audit(bars(420),hold=5)
        self.assertGreater(report["unknown"],0)
        self.assertEqual(report["unknown"],report["candidates"])
        for arms in report["costs"].values():
            for arm in arms.values():
                self.assertEqual(arm["missedProfitable"],0)
                self.assertEqual(arm["avoidedLosses"],0)
                self.assertEqual(arm["accepted"]["cases"],0)

    def test_no_candidates(self):
        result=audit.audit(bars(50))
        self.assertEqual(result["status"],"insufficient_evidence")
        self.assertEqual(result["candidates"],0)


if __name__=="__main__":
    unittest.main()
