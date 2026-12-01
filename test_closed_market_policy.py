import json
import unittest
from datetime import datetime

from unittest.mock import patch

from closed_market_policy import closed_seconds, historical_ticks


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

    def test_scheduled_history_waits_before_first_work_and_rechecks_each_cycle(self):
        # Both closed, one open, both closed again, both open.
        with patch("closed_market_policy.closed_seconds",
                   side_effect=[300, 500, 0, 400, 240, 300, 0, 0]), \
                patch("closed_market_policy.time.sleep") as sleep:
            ticks = historical_ticks(30)
            next(ticks)
            self.assertEqual([c.args[0] for c in sleep.call_args_list], [30, 330])
            next(ticks)
            self.assertEqual([c.args[0] for c in sleep.call_args_list],
                             [30, 330, 900, 270])
