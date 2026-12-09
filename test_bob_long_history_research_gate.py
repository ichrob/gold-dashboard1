import copy
import json
import unittest
from pathlib import Path
from unittest.mock import patch

import bob_long_history_research_gate as gate

PATH=Path(__file__).resolve().parent/"research_evidence/2580/2026-12-07-exploratory-results.json"


class GateTests(unittest.TestCase):
    def setUp(self):
        self.doc=json.loads(PATH.read_text())

    def test_actual_exploratory_results_rejected(self):
        r=gate.evaluate(self.doc)
        self.assertEqual(r["status"],"no_qualified_candidate")
        self.assertEqual(r["researchCandidates"],[])
        self.assertEqual(len(r["rejections"]),6)
        self.assertTrue(all(r["rejections"].values()))
        self.assertFalse(r["holdoutOpened"])
        self.assertFalse(r["productionApproved"])

    def test_favorable_metrics_cannot_autoapprove(self):
        for cohort in gate.COHORTS:
            row=self.doc["studies"][1]["metrics"][cohort]["trend_control"]
            for c in gate.COSTS:
                row["costs"][c].update(profitFactor=1.3,netPct=10,
                                      closedDrawdownPct=5,expectancyBps=.2)
        r=gate.evaluate(self.doc)
        self.assertIn("trend_control",r["researchCandidates"])
        self.assertFalse(r["productionApproved"])
        self.assertFalse(r["holdoutPermitted"])

    def test_missing_cost_rejected(self):
        del self.doc["studies"][1]["metrics"]["validation"]["trend_control"]["costs"]["2"]
        with self.assertRaisesRegex(ValueError,"cost model"):
            gate.evaluate(self.doc)

    def test_wrong_source(self):
        self.doc["studies"][1]["sourceSha256"]="0"*64
        with self.assertRaises(ValueError):
            gate.evaluate(self.doc)

    def test_falsely_independent_validation(self):
        self.doc["studies"][1]["validationReused"]=False
        with self.assertRaises(ValueError):
            gate.evaluate(self.doc)

    def test_mismatched_cohorts(self):
        self.doc["studies"][1]["counts"]["validation"]["bars"]-=1
        with self.assertRaises(ValueError):
            gate.evaluate(self.doc)

    def test_render_refusal(self):
        with patch.dict("os.environ",{"RENDER":"true"}):
            with self.assertRaisesRegex(ValueError,"external executor"):
                gate.evaluate(self.doc)


if __name__=="__main__":
    unittest.main()
