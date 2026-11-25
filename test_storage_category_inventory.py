import unittest
import storage_category_inventory as inventory


class StorageCategoryInventoryTests(unittest.TestCase):
    def test_exact_partition_and_daily_delta(self):
        samples = [(172800, 150, {"bob_metric_checks": 60, "bob_paper_cases": 30, "private_other": 20}),
                   (86400, 120, {"bob_metric_checks": 40, "bob_paper_cases": 25, "private_other": 20})]
        result = inventory.report(samples, [("bob_metric_checks", 60, 12, 2, None)])
        rows = {row["category"]: row for row in result["rows"]}
        self.assertEqual(sum(r["allocatedBytes"] for r in rows.values()), 150)
        self.assertEqual(rows["quality"]["dailyGrowthBytes"], 20)
        self.assertEqual(rows["quality"]["estimatedRows"], 12)
        self.assertIsNone(rows["simulation"]["estimatedRows"])
        self.assertEqual(rows["unclassifiedRelations"]["allocatedBytes"], 20)
        self.assertEqual(rows["databaseOther"]["allocatedBytes"], 40)
        self.assertFalse(result["deletionAuthorized"])
        self.assertEqual(inventory.project(result), result)

    def test_missing_or_inconsistent_measurement(self):
        self.assertEqual(inventory.report([], [])["status"], "not-observed")
        result = inventory.report([(100, 1, {"bob_metric_checks": 2})], [])
        self.assertEqual(result["status"], "inconsistent-snapshot")
        self.assertEqual(result["rows"], [])

    def test_no_daily_claim_on_schema_change_or_missing_slot(self):
        for baseline in [(86400, 20, {"bob_metric_checks": 10}),
                         (86399, 20, {"bob_metric_checks": 10, "other": 1})]:
            result = inventory.report([(172800, 30, {"bob_metric_checks": 20, "other": 1}), baseline], [])
            self.assertIsNone(result["baselineAt"])
            self.assertTrue(all(row["dailyGrowthBytes"] is None for row in result["rows"]))

    def test_project_rejects_unknown_category_and_claimed_savings(self):
        result = inventory.report([(172800, 100, {"bob_metric_checks": 50})], [])
        result["rows"][0]["physicalBytesFreed"] = 500
        result["rows"][0]["archivableBytes"] = 500
        result["deletionAuthorized"] = True
        clean = inventory.project(result)
        self.assertFalse(clean["deletionAuthorized"])
        self.assertIsNone(clean["rows"][0]["physicalBytesFreed"])
        self.assertIsNone(clean["rows"][0]["archivableBytes"])
        result["rows"][0]["category"] = "secret"
        self.assertEqual(inventory.project(result)["status"], "not-observed")


if __name__ == "__main__":
    unittest.main()
