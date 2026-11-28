import json
import unittest
from datetime import datetime

from closed_market_policy import closed_seconds, historical_delay, history_caught_up


def ms(stamp):
    return int(datetime.fromisoformat(stamp).timestamp()*1000)


def env_for(scope, start, end, confirmed=True):
    return {"BOB_CONFIRMED_MARKET_CLOSURES": json.dumps([{
        "scope":scope, "start":start, "end":end,
        "source":"https://example.invalid/fixture-calendar",
        "confirmed":confirmed}])}


class ClosedMarketPolicyTests(unittest.TestCase):
    def test_weekend_existing_zurich_boundary(self):
        for scope in ("gold","products"):
            self.assertEqual(closed_seconds(scope, ms("2026-11-29T23:50:00+01:00"), {}),600)
            self.assertEqual(closed_seconds(scope, ms("2026-11-30T00:00:00+01:00"), {}),0)

    def test_scoped_confirmed_early_closure(self):
        env = env_for("products","2026-11-27T18:00:00+01:00","2026-11-27T22:00:00+01:00")
        now=ms("2026-11-27T19:00:00+01:00")
        self.assertEqual(closed_seconds("products",now,env),10800)
        self.assertEqual(closed_seconds("gold",now,env),0)
        self.assertEqual(closed_seconds("products",ms("2026-11-27T22:00:00+01:00"),env),0)

    def test_invalid_entry_preserves_verified_closure_in_either_order(self):
        key = "BOB_CONFIRMED_MARKET_CLOSURES"
        valid, = json.loads(env_for("products", "2026-11-27T18:00:00+01:00",
                                    "2026-11-27T22:00:00+01:00")[key])
        invalid = {**valid, "start": "invalid"}
        for entries in ([valid, invalid], [invalid, valid]):
            self.assertEqual(closed_seconds("products", ms("2026-11-27T19:00:00+01:00"),
                                            {key: json.dumps(entries)}), 10800)

    def test_holiday_advisory_and_invalid_data_never_imply_closure(self):
        now=ms("2026-11-26T12:00:00+01:00")
        for env in ({}, {"BOB_CONFIRMED_MARKET_CLOSURES":"bad"},
                    env_for("gold","2026-11-26T00:00:00+01:00","2026-11-27T00:00:00+01:00",False),
                    env_for("gold","2026-11-26T00:00:00","2026-11-27T00:00:00")):
            self.assertEqual(closed_seconds("gold",now,env),0)

    def test_backlog_and_errors_never_count_as_completed(self):
        now=ms("2026-11-28T12:00:00+01:00")
        for family, result in (
            ("history",{"status":"observed","areas":{"diagnoses":"page-recorded","decisions":"caught-up-as-observed"}}),
            ("quality",{"status":"caught-up-as-observed","historicalReviewStatus":"memory-headroom-unavailable"}),
            ("paper",{"status":"deferred"}),
            ("improvement",{"status":"busy"})):
            self.assertFalse(history_caught_up(family,result))
            self.assertEqual(historical_delay(family,result,now,{}),900)

    def test_caught_up_workers_sleep_through_common_closure(self):
        now=ms("2026-11-28T12:00:00+01:00")
        for family,result in (
            ("history",{"status":"observed","areas":{"diagnoses":"caught-up-as-observed","decisions":"caught-up-as-observed"}}),
            ("quality",{"status":"caught-up-as-observed","historicalReviewStatus":"scope-traversed"}),
            ("paper",{"status":"caught-up-as-observed"}),
            ("improvement",{"status":"caught-up-as-observed"})):
            self.assertTrue(history_caught_up(family,result))
            self.assertEqual(historical_delay(family,result,now,{}),36*3600)

    def test_short_closure_does_not_delay_reopening_by_15_minutes(self):
        now=ms("2026-11-29T23:59:00+01:00")
        self.assertEqual(historical_delay("paper", {"status":"caught-up-as-observed"},now,{}),60)
