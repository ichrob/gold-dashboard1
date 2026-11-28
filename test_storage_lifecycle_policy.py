import gzip
import unittest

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
