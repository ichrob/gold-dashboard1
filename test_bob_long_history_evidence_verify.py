import copy
import json
import unittest
from pathlib import Path
from unittest.mock import patch

import bob_long_history_evidence_verify as verifier

PATH = Path(__file__).resolve().parent / "research_evidence/2580/2026-12-07-exploratory-results.json"


def synthetic_log(value):
    return ("2026-12-07T19:00:00.000Z " + json.dumps(value) + "\n").encode()


def synthetic_receipts(doc):
    """Synthetic reconstruction solely to test the parser/projection contract."""
    records = {}
    for s in doc["studies"]:
        rep = dict(counts=copy.deepcopy(s["counts"]), results={}, automaticOrder=False, liveRuleChanged=False,
                   **{k:s[k] for k in ("holdoutScored", "productNetValidated", "fullHistoryAccepted")})
        if s["kind"] == "risk_sized_mtf":
            rep["validationReused"] = s["validationReused"]
        for cohort, rows in s["metrics"].items():
            original = {}
            for name, row in rows.items():
                if s["kind"] == "unscaled_baseline":
                    for cost, metrics in row["costs"].items():
                        original[f"{name}:{cost}"] = copy.deepcopy(metrics)
                else:
                    original[name] = dict({k:v for k,v in row.items() if k != "costs"},
                                          costResults=copy.deepcopy(row["costs"]))
            rep["results"][cohort] = original
        records[s["kind"]] = dict(report=rep, sourceProof={"sha256":s["sourceSha256"]},
                                  upstreamCommit=doc["sourceCommit"])
    return records


class OriginalEvidenceTests(unittest.TestCase):
    def setUp(self):
        self.doc = json.loads(PATH.read_text())
        self.originals = synthetic_receipts(self.doc)

    def logs(self):
        return {kind:synthetic_log(record) for kind, record in self.originals.items()}

    def test_exact_projection_never_approves(self):
        r = verifier.verify(self.doc, self.logs())
        self.assertEqual(r["comparedFields"], 1161)
        self.assertEqual(r["gateStatus"], "no_qualified_candidate")
        self.assertFalse(r["originalLogAuthenticityEstablished"])
        self.assertFalse(r["holdoutPermitted"])
        self.assertFalse(r["productionApproved"])

    def test_stored_metric_tampered(self):
        self.doc["studies"][1]["metrics"]["validation"]["trend_mtf"]["costs"]["1"]["netPct"] += 0.01
        with self.assertRaisesRegex(ValueError, "original evidence differs"):
            verifier.verify(self.doc, self.logs())

    def test_missing_metric_rejected(self):
        del self.doc["studies"][0]["metrics"]["development"]["adaptive"]["costs"]["24"]["trades"]
        with self.assertRaisesRegex(ValueError, "incomplete compact metric"):
            verifier.verify(self.doc, self.logs())

    def test_missing_baseline_candidate_rejected(self):
        del self.doc["studies"][0]["metrics"]["validation"]["random_control"]
        with self.assertRaisesRegex(ValueError, "candidate projection incomplete"):
            verifier.verify(self.doc, self.logs())

    def test_wrong_job_identity(self):
        self.doc["studies"][0]["jobId"] += 1
        with self.assertRaisesRegex(ValueError, "job identity mismatch"):
            verifier.verify(self.doc, self.logs())

    def test_duplicate_original_report(self):
        logs = self.logs()
        logs["unscaled_baseline"] += logs["unscaled_baseline"]
        with self.assertRaisesRegex(ValueError, "exactly one"):
            verifier.verify(self.doc, logs)

    def test_log_source_mismatch(self):
        self.originals["risk_sized_mtf"]["sourceProof"]["sha256"] = "0"*64
        with self.assertRaisesRegex(ValueError, "source identity mismatch"):
            verifier.verify(self.doc, self.logs())

    def test_holdout_cannot_be_opened(self):
        self.doc["studies"][1]["holdoutScored"] = True
        self.originals["risk_sized_mtf"]["report"]["holdoutScored"] = True
        with self.assertRaisesRegex(ValueError, "gate not satisfied"):
            verifier.verify(self.doc, self.logs())

    def test_numeric_lexical_normalization_not_boolean(self):
        self.assertTrue(verifier.same(100.0, 100))
        self.assertFalse(verifier.same(False, 0))
        self.assertFalse(verifier.same(None, 0))
        self.assertFalse(verifier.same(float("inf"), float("inf")))

    def test_render_refusal(self):
        with patch.dict("os.environ", {"RENDER":"true"}):
            with self.assertRaisesRegex(ValueError,"external executor"):
                verifier.verify(self.doc, self.logs())


if __name__ == "__main__":
    unittest.main()
