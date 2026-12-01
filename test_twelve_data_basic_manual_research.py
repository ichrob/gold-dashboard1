"""Offline-only tests; never call Twelve Data or require a live API key."""
import json
import sqlite3
import unittest
from unittest.mock import patch
from datetime import datetime, timezone
from urllib.parse import parse_qs, urlparse

import twelve_data_basic_manual_research as td


NOW = datetime(2026, 11, 22, 10, 0, tzinfo=timezone.utc)
START = "2026-11-17T10:00:00"
END = "2026-11-17T12:00:00"


def candle(at="2026-11-17 11:00:00"):
    return {"datetime": at, "open": "4050.1", "high": "4055.2",
            "low": "4048.0", "close": "4052.0"}


def payload(symbol="XAU/USD", interval="1h"):
    return {"meta": {"symbol": symbol, "interval": interval},
            "values": [candle()]}


class BasicManualResearchTests(unittest.TestCase):
    def setUp(self):
        self.db = sqlite3.connect(":memory:")
        self.db.executescript(td.SCHEMA)
        self.env = {"BOB_TWELVE_BASIC_MANUAL_ENABLED": "1",
                    "BOB_TWELVE_ACCOUNT_EXCLUSIVE": "1",
                    "TWELVE_DATA_API_KEY": "fake-offline-key"}

    def tearDown(self):
        self.db.close()

    def test_disabled_by_default_and_no_request(self):
        def forbidden(*args):
            self.fail("No network request allowed")
        self.assertEqual(td.run(self.db, "bars", "XAU/USD", "1h", START, END,
                                env={}, now=NOW, requester=forbidden)["status"], "disabled")
        self.assertEqual(td.run(self.db, "bars", "XAU/USD", "1h", START, END,
                                env={"BOB_TWELVE_BASIC_MANUAL_ENABLED": "1"},
                                now=NOW, requester=forbidden)["status"],
                         "account-use-unconfirmed")

    def test_no_key(self):
        env = dict(self.env)
        env.pop("TWELVE_DATA_API_KEY")
        self.assertEqual(td.run(self.db, "bars", "XAU/USD", "1h", START, END,
                                env=env, now=NOW)["status"], "api-key-not-configured")

    def test_allowlisted_intervals_and_chf_pairs(self):
        for sym in ("XAU/USD", "EUR/CHF", "CHF/EUR", "EUR/USD", "USD/CHF"):
            for interval in td.INTERVAL_DAYS:
                if interval == "1day":
                    a, b = "2026-11-15", "2026-11-18"
                else:
                    a, b = START, END
                url = td.build_url("bars", sym, interval, a, b, NOW)
                params = parse_qs(urlparse(url).query)
                self.assertEqual(params["symbol"], [sym])
                self.assertEqual(params["interval"], [interval])
                if interval != "1day":
                    self.assertEqual(params["timezone"], ["UTC"])
                else:
                    self.assertNotIn("timezone", params)

    def test_earliest_and_forbidden_scopes(self):
        url = td.build_url("earliest", "CHF/EUR", "4h", now=NOW)
        self.assertIn("/earliest_timestamp?", url)
        self.assertNotIn("apikey", url)
        for opts in [
            ("bars", "BTC/USD", "1h", START, END),
            ("bars", "XAU/USD", "2min", START, END),
            ("bars", "XAU/USD", "1h", START, "2026-11-22T09:00:00"),
            ("bars", "XAU/USD", "1min", "2026-11-14T00:00:00", END),
            ("earliest", "XAU/USD", "1h", START, END),
        ]:
            with self.subTest(opts=opts), self.assertRaises(ValueError):
                td.build_url(*opts, now=NOW)

    def test_closed_valid_ohlc_and_reject_wrong_source(self):
        self.assertEqual(td.validate("bars", payload(), "XAU/USD", "1h", START, END), 1)
        with self.assertRaises(ValueError):
            td.validate("bars", payload(symbol="EUR/CHF"), "XAU/USD", "1h", START, END)
        p = payload()
        p["values"][0]["low"] = "4052.1"
        with self.assertRaises(ValueError):
            td.validate("bars", p, "XAU/USD", "1h", START, END)
        p = payload()
        p["values"] = [candle(), candle()]
        with self.assertRaises(ValueError):
            td.validate("bars", p, "XAU/USD", "1h", START, END)
        with self.assertRaises(ValueError):
            td.validate("bars", {"status": "error", "message": "premium"},
                        "XAU/USD", "1h", START, END)

    def test_provider_datetime_space_and_iso_t_both_parse(self):
        # Twelve Data documents ISO 'T' for request boundaries, while its
        # time_series response example uses a literal space.
        self.assertEqual(td.validate("bars", payload(), "XAU/USD", "1h", START, END), 1)
        p = payload()
        p["values"][0]["datetime"] = "2026-11-17T11:00:00"
        self.assertEqual(td.validate("bars", p, "XAU/USD", "1h", START, END), 1)
        p["values"][0]["datetime"] = "2026-11-17X11:00:00"
        with self.assertRaises(ValueError):
            td.validate("bars", p, "XAU/USD", "1h", START, END)

    def test_earliest_requires_both_documented_fields(self):
        self.assertEqual(td.validate("earliest",
                {"datetime": "1980-12-12", "unix_time": 345479400},
                "XAU/USD", "1day"), 1)
        self.assertEqual(td.validate("earliest",
                {"datetime": "2019-09-20 00:00:00", "unix_time": 1568937600},
                "XAU/USD", "1min"), 1)
        for invalid in [
            {"datetime": "1980-12-12"},
            {"datetime": "nonsense", "unix_time": 345479400},
            {"datetime": "1980-12-12", "unix_time": "345479400"},
            {"datetime": "1980-12-12", "unix_time": False},
        ]:
            with self.subTest(invalid=invalid), self.assertRaises(ValueError):
                td.validate("earliest", invalid, "XAU/USD", "1day")

    def test_daily_keeps_original_sydney_dates(self):
        p = {"meta": {"symbol": "XAU/USD", "interval": "1day"},
             "values": [{"datetime": "2026-11-17", "open": "4050",
                         "high": "4054", "low": "4048", "close": "4051"}]}
        self.assertEqual(td.validate("bars", p, "XAU/USD", "1day",
                                     "2026-11-16", "2026-11-18"), 1)

    def test_quota_rejection_is_atomic(self):
        t = int(NOW.timestamp())
        self.assertTrue(td.reserve(self.db, "bars", t))
        self.assertTrue(td.reserve(self.db, "bars", t))
        self.assertFalse(td.reserve(self.db, "bars", t))
        for i in range(2, 6):
            self.assertTrue(td.reserve(self.db, "bars", t + i * 120))
        self.assertFalse(td.reserve(self.db, "bars", t + 800))
        self.assertEqual(self.db.execute("SELECT COUNT(*) FROM twelve_requests").fetchone()[0], 6)

    def test_storage_is_private_and_never_a_live_result(self):
        calls = []
        def requester(url, key):
            calls.append((url, key))
            return payload()
        result = td.run(self.db, "bars", "XAU/USD", "1h", START, END,
                        env=self.env, now=NOW, requester=requester)
        self.assertEqual(result["status"], "stored-research-only")
        self.assertFalse(result["usableAsLiveBar"])
        self.assertFalse(result["usableForTrading"])
        self.assertEqual(len(calls), 1)
        self.assertNotIn("fake-offline-key", calls[0][0])
        self.assertEqual(self.db.execute(
            "SELECT COUNT(*) FROM twelve_research_originals").fetchone()[0], 1)
        self.assertNotIn("4052", str(result))

    def test_transport_credit_evidence_without_network(self):
        class FakeResponse:
            def __init__(self, weight):
                self.headers = {} if weight is None else {"Api-Credits-Request": weight}
            def __enter__(self):
                return self
            def __exit__(self, *args):
                return False
            def read(self, size):
                return json.dumps(payload()).encode()

        for weight, expected in [("1", 1), ("2", 2), (None, None)]:
            with self.subTest(weight=weight), patch.object(td, "build_opener") as opener:
                opener.return_value.open.return_value = FakeResponse(weight)
                result = td.request_json(td.build_url("bars", "XAU/USD", "1h", START, END, NOW),
                                         "fake-offline-key")
                self.assertEqual(result.credits_observed, expected)
                self.assertEqual(json.dumps(result, sort_keys=True),
                                 json.dumps(payload(), sort_keys=True))
        for invalid in ("0", "3", "unknown"):
            with self.subTest(invalid=invalid), patch.object(td, "build_opener") as opener:
                opener.return_value.open.return_value = FakeResponse(invalid)
                with self.assertRaises(ValueError):
                    td.request_json(td.build_url("bars", "XAU/USD", "1h", START, END, NOW),
                                    "fake-offline-key")

    def test_credit_receipt_does_not_invent_missing_header_or_reduce_reservation(self):
        for observed in (1, None):
            result = td.run(self.db, "bars", "XAU/USD", "1h", START, END,
                            env=self.env, now=NOW,
                            requester=lambda *_: td.ProviderPayload(payload(), observed))
            self.assertEqual(result["providerCreditsObserved"], observed)
            self.assertEqual(result["reservedCredits"], 2)
            self.assertEqual(result["creditEvidence"],
                             "header-observed" if observed is not None else "not-observed")
            self.assertNotIn("4052", str(result))
        self.assertEqual(self.db.execute(
            "SELECT SUM(credits_reserved) FROM twelve_requests").fetchone()[0], 4)
        raw = self.db.execute("SELECT response_json FROM twelve_research_originals").fetchone()[0]
        self.assertEqual(json.loads(raw), payload())

    def test_failed_validation_consumes_budget_without_retry(self):
        calls = []
        def bad_request(url, key):
            calls.append(url)
            return {"status": "error"}
        result = td.run(self.db, "bars", "XAU/USD", "1h", START, END,
                        env=self.env, now=NOW, requester=bad_request)
        self.assertEqual(result["status"], "provider-or-validation-failed")
        self.assertEqual(len(calls), 1)
        self.assertEqual(self.db.execute("SELECT COUNT(*) FROM twelve_requests").fetchone()[0], 1)
        self.assertEqual(self.db.execute("SELECT COUNT(*) FROM twelve_research_originals").fetchone()[0], 0)


if __name__ == "__main__":
    unittest.main()
