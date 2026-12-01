import gzip
import unittest
from unittest.mock import MagicMock, patch

import storage_lifecycle_policy as policy


class StorageLifecyclePolicyTests(unittest.TestCase):
    def test_lossless_and_smaller(self):
        raw = b'{"same":"value"}\n' * 1000
        blob = policy.compress_batch(raw)
        self.assertLess(len(blob), len(raw))
        self.assertEqual(gzip.decompress(blob), raw)
        self.assertEqual(policy.compress_batch(raw), blob)

    def test_no_expansion(self):
        self.assertIsNone(policy.compress_batch(b'x'))

    def test_no_gain_advances_analysis_scan_without_writing(self):
        import cold_analysis
        conn, drive = MagicMock(), MagicMock()
        conn.autocommit = True
        result = ([[1, "analysis", 1, "fixture", {}]], (1, 1), {"scannedRows": 1})
        with patch("cold_analysis_candidate_scan.scan", return_value=result), \
                patch("cold_analysis_candidate_scan.commit_cursor") as advance, \
                patch.object(cold_analysis, "compress_batch", return_value=None):
            report = cold_analysis.offload_batch(conn, drive)
        self.assertEqual(report["status"], "not-smaller")
        advance.assert_called_once_with((1, 1))
        drive.upload.assert_not_called()
        conn.execute.assert_not_called()

    def test_bounded_input(self):
        for raw in (b'', 'not bytes', b'x' * (policy.MAX_RAW_BATCH_BYTES + 1)):
            with self.subTest(size=len(raw)):
                with self.assertRaises(ValueError):
                    policy.compress_batch(raw)

    def test_rule_does_not_claim_cleanup(self):
        report = policy.report()
        self.assertEqual(report['supersededReportGraceHours'], 24)
        self.assertFalse(report['additionalBackupOfProvenDuplicates'])
        self.assertIsNone(report['physicalBytesFreed'])
