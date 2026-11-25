import unittest
from unittest.mock import patch
from datetime import datetime, timezone

import confirmed_scenario_shadow as shadow

NOW = int(datetime(2026, 11, 24, 15, 15, tzinfo=timezone.utc).timestamp()*1000)
PROFILES = {
    "trend800nov": dict(capital=800., exposure=.65, blocked=True, reason="ema-stretch"),
    "noema5000nov": dict(capital=5000., exposure=.65, blocked=True, reason="movement"),
    "flex1000": dict(capital=1000., exposure=.5, blocked=True, reason="daily-loss-cap"),
    "early800": dict(capital=800., exposure=.35, blocked=False, reason="model-position-open"),
}


def step(old, now, price=3600., source_at=None, side="SHORT", bar=None,
         valid=True, atr=2., profiles=PROFILES):
    at = now if source_at is None else source_at
    quote = dict(available=valid, estimated=False, at=at, price=price)
    market = dict(ready=True, priceFresh=True, direction=side,
                  analysisBarAt=NOW-300000 if bar is None else bar,
                  dataAt=at, price=price)
    with patch.object(shadow.timing, "source", return_value=quote), \
         patch.object(shadow, "original_atr", return_value=(atr, None if atr else "minute-history-gap")):
        return shadow.advance(old, {}, market, now, profiles)


class ConfirmedScenarioShadowTests(unittest.TestCase):
    def test_confirmed_short_all_profiles_even_when_blocked(self):
        original = shadow.seed(NOW)
        s = step(original, NOW)
        self.assertEqual(original["scenarios"], 0)
        self.assertEqual(s["scenarios"], 1)
        self.assertEqual(set(s["active"][0]["arms"]), set(PROFILES))
        self.assertEqual(s["active"][0]["status"], "pending")
        self.assertEqual(s["profiles"]["noema5000nov"]["blockedScenarios"], 1)
        s = step(s, NOW+30000, price=3599.)
        case = s["active"][0]
        self.assertEqual(case["status"], "open")
        self.assertEqual(case["entrySourceAt"], NOW+30000)
        self.assertEqual(case["stop"], 3602.)
        self.assertEqual(case["target"], 3593.)
        self.assertFalse(case["realOrders"])
        self.assertEqual(s["scenarios"], 1)
        for a in s["profiles"].values():
            self.assertEqual(a["entries"], 1)
        s = step(s, NOW+60000, price=3592.)
        self.assertEqual(s["recent"][-1]["exitReason"], "target")
        self.assertEqual(s["profiles"]["noema5000nov"]["closed"], 1)
        self.assertGreater(s["profiles"]["noema5000nov"]["netEur"], 0)

    def test_original_time_not_reused_and_gap_unpriced(self):
        s = step(shadow.seed(NOW), NOW)
        s = step(s, NOW+30000, source_at=NOW)
        self.assertEqual(s["active"][0]["status"], "pending")
        s = step(s, NOW+91000, valid=False)
        self.assertFalse(s["active"])
        self.assertEqual(s["recent"][-1]["exitReason"], "observation-gap")
        self.assertIsNone(s["recent"][-1]["arms"]["trend800nov"]["netEur"])

    def test_missing_atr_not_fabricated(self):
        s = step(shadow.seed(NOW), NOW, atr=None)
        self.assertEqual(s["scenarios"], 1)
        self.assertFalse(s["active"])
        self.assertEqual(s["recent"][-1]["exitReason"], "minute-history-gap")
        self.assertEqual(s["profiles"]["flex1000"]["inconclusive"], 1)

    def test_long_stop_and_same_bar_dedup(self):
        s = step(shadow.seed(NOW), NOW, side="LONG")
        s = step(s, NOW+30000, side="LONG", price=3600.)
        s = step(s, NOW+60000, side="LONG", price=3596.)
        self.assertEqual(s["scenarios"], 1)
        self.assertEqual(s["recent"][-1]["exitReason"], "stop")
        self.assertLess(s["profiles"]["trend800nov"]["netEur"], 0)

    def test_neutral_and_stale_signal_no_entry(self):
        s = step(shadow.seed(NOW), NOW, side="NEUTRAL")
        s = step(s, NOW+30000, bar=NOW-21*60000)
        self.assertEqual(s["scenarios"], 0)


if __name__ == "__main__":
    unittest.main()
