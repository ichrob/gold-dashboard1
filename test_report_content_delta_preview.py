import json
import tempfile
from pathlib import Path
import unittest

import report_content_delta_preview as delta


def report(i, content=None, version="v1"):
    return {"reportType": "research", "schemaVersion": version,
            "context": {"observedAt": i, "source": "fixture"},
            "content": {"finding": "same evidence", "n": 50}
            if content is None else content}


class ReportDeltaTests(unittest.TestCase):
    def test_exact_duplicates_and_distinct_measurements(self):
        items = [report(1), report(2), report(2),
                 report(3, {"finding": "same evidence", "n": 51}),
                 report(4, version="v2")]
        bundle = delta.pack(items)
        self.assertEqual(len(bundle["contents"]), 3)
        self.assertEqual(len(bundle["occurrences"]), 5)
        self.assertEqual(delta.canonical(list(delta.unpack(bundle))),
                         delta.canonical(items))
        result = delta.preview(items)
        self.assertEqual(result["repeatedContents"], 2)
        self.assertTrue(result["canonicalReconstructionVerified"])
        self.assertFalse(result["deletionPermitted"])
        self.assertEqual(result["physicalBytesFreed"], 0)

    def test_context_and_schema_cannot_be_omitted(self):
        item = report(1)
        item["context"] = {}
        with self.assertRaises(ValueError):
            delta.pack([item])
        item = report(1)
        item["extra"] = "must not discard"
        with self.assertRaises(ValueError):
            delta.pack([item])

    def test_tampered_content_and_reference_rejected(self):
        bundle = delta.pack([report(1), report(2)])
        key = bundle["occurrences"][0]["ref"]
        bundle["contents"][key]["content"] = {"n": 0}
        with self.assertRaisesRegex(ValueError, "hash mismatch"):
            list(delta.unpack(bundle))
        bundle = delta.pack([report(1)])
        bundle["occurrences"][0]["ref"] = "missing"
        with self.assertRaisesRegex(ValueError, "reference"):
            list(delta.unpack(bundle))

    def test_duplicate_json_key_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "reports.json"
            path.write_text('[{"content": 1, "content": 2}]')
            with self.assertRaisesRegex(ValueError, "Duplicate JSON key"):
                delta.read_records(path)

    def test_precision_loss_and_nonfinite_numbers_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "reports.json"
            for value in ("1.0000000000000000001", "NaN", "1e999"):
                path.write_text("[{\"n\":" + value + "}]")
                with self.assertRaises(ValueError):
                    delta.read_records(path)

    def test_compressed_size_measured_not_assumed(self):
        items = [report(i, {"finding": "a long repeated result " * 100})
                 for i in range(100)]
        result = delta.preview(items)
        self.assertEqual(result["uniqueContents"], 1)
        self.assertGreater(result["canonicalBytesBefore"],
                           result["canonicalBytesAfter"])
        self.assertEqual(result["estimatedGzipNetBytes"],
                         result["gzipBytesBefore"]-result["gzipBytesAfter"])


if __name__ == "__main__":
    unittest.main()
