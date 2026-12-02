import unittest
from concurrent.futures import ThreadPoolExecutor
from json_egress_counter import EgressCounter, ROUTES


class EgressCounterTests(unittest.TestCase):
    def test_hour_rollover_and_query_redaction(self):
        counter = EgressCounter()
        self.assertIsNone(counter.record("/health?token=secret", 100, 1))
        self.assertIsNone(counter.record("/health", 20, 2))
        counter.record("/private/secret", 8, 3)
        self.assertEqual(counter.record("/health", 7, 3600), {
            "utcHour": 0, "routes": {"/health": [2, 120], "other": [1, 8]}})
        self.assertEqual(counter.record("/health", 0, 7200)["routes"],
                         {"/health": [1, 7]})

    def test_report_and_market_routes_separate_from_unknown(self):
        counter = EgressCounter()
        counter.record("/diagnostics?private=secret", 1200, 10)
        counter.record("/market-candles/read", 4000, 20)
        counter.record("/market-spots/read", 2000, 30)
        counter.record("/research-status", 100, 40)
        counter.record("/unknown/private", 10, 50)
        result = counter.record("/health", 1, 3600)
        self.assertEqual(result["routes"], {
            "/diagnostics": [1, 1200],
            "/market-candles/read": [1, 4000],
            "/market-spots/read": [1, 2000],
            "/research-status": [1, 100],
            "other": [1, 10],
        })

    def test_bounded_cardinality(self):
        counter = EgressCounter()
        for i in range(1000):
            counter.record("/unknown/" + str(i), 10, 1)
        report = counter.record("/health", 1, 3600)
        self.assertEqual(report["routes"], {"other": [1000, 10000]})
        self.assertLessEqual(len(report["routes"]), len(ROUTES) + 1)

    def test_concurrent_counts_and_bad_length(self):
        counter = EgressCounter()
        with ThreadPoolExecutor(max_workers=8) as pool:
            list(pool.map(lambda _: counter.record("/health", 3, 1), range(1000)))
        counter.record("/health", -1, 1)
        self.assertEqual(counter.record("/health", 1, 3600)["routes"],
                         {"/health": [1000, 3000]})

    def test_clock_reversal_does_not_drop_counts(self):
        counter = EgressCounter()
        counter.record("/health", 1, 3601)
        self.assertIsNone(counter.record("/health", 2, 1))
        self.assertEqual(counter.record("/health", 1, 7200)["routes"],
                         {"/health": [2, 3]})


if __name__ == "__main__":
    unittest.main()
