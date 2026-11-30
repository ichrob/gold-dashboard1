"""Offline heartbeat cadence feasibility only; never writes a live checkpoint.

The durable clock is not a current observation clock. A deferred tick has no
durable ACK. Active states and all substantive changes are persisted promptly.
No new runtime contract or cadence is enabled by these tests.
"""
import unittest

from test_paper_shadow_physical_wal import body, synthetic_history


def disposition(durable, candidate, observed_at, interval_ms):
    """Test-only policy; observed_at is the last local accepted input clock."""
    if candidate["checkedAt"] <= observed_at:
        return "duplicate"
    if (body(durable) != body(candidate) or durable["active"]
            or candidate["active"] or
            candidate["checkedAt"] - durable["checkedAt"] >= interval_ms):
        return "persist-required"
    return "observed-only-not-durable"


class ShadowCadenceFeasibility(unittest.TestCase):
    def test_idle_cadence_tradeoff_and_restart(self):
        initial, step, _, _ = synthetic_history()
        self.assertFalse(initial["active"])
        results = {}
        for interval in (60000, 300000):
            full = durable = initial
            observed_at = initial["checkedAt"]
            writes = max_precommit_age = 0
            for i in range(1, 61):
                now = initial["checkedAt"] + i * 30000
                full = step(full, now)
                candidate = step(durable, now)
                self.assertEqual(candidate, full)
                max_precommit_age = max(max_precommit_age, now-durable["checkedAt"])
                action = disposition(durable, candidate, observed_at, interval)
                observed_at = now
                if action == "persist-required":
                    durable = candidate
                    writes += 1
                else:
                    self.assertEqual(action, "observed-only-not-durable")
                    self.assertLess(durable["checkedAt"], now)
                    self.assertEqual(body(durable), body(full))
                self.assertEqual(disposition(durable, candidate, observed_at, interval),
                                 "duplicate")
            self.assertEqual(durable, full)
            results[interval] = (writes, max_precommit_age)
        self.assertEqual(results, {60000: (30, 60000), 300000: (6, 300000)})
        # 5 minutes cannot preserve a 90-second persisted-heartbeat budget.
        self.assertGreater(results[300000][1], 90000)
        # 60 seconds has just 30 seconds of theoretical margin, not a
        # production guarantee under scheduler/network delay.
        self.assertLess(results[60000][1], 90000)
        print("BOB_SHADOW_CADENCE_OFFLINE ticks=60 writes_60s=30 writes_300s=6 "
              "max_precommit_age_60s=60 max_precommit_age_300s=300 "
              "five_minute_freshness_compatible=false live_verified=false")

    def test_substantive_transition_and_lost_observation(self):
        initial, step, _, profiles = synthetic_history()
        at = initial["checkedAt"]+30000
        volatile = step(initial, at)
        self.assertEqual(disposition(initial, volatile, initial["checkedAt"], 300000),
                         "observed-only-not-durable")
        # Simulated process crash: recover only the acknowledged checkpoint.
        durable = initial
        self.assertNotEqual(durable["checkedAt"], volatile["checkedAt"])
        self.assertEqual(body(durable), body(volatile))
        # Next natural observation does not fabricate the lost observation.
        at += 30000
        nxt = step(durable, at, side="LONG", profiles=profiles)
        self.assertEqual(nxt, step(volatile, at, side="LONG", profiles=profiles))
        self.assertEqual(disposition(durable, nxt, durable["checkedAt"], 300000),
                         "persist-required")
        self.assertEqual(nxt["active"][0]["status"], "pending")
        for price in (2600., 2604.):
            at += 30000
            candidate = step(nxt, at, price=price)
            self.assertEqual(disposition(nxt, candidate, nxt["checkedAt"], 300000),
                             "persist-required")
            nxt = candidate
        self.assertFalse(nxt["active"])
        self.assertEqual(nxt["recent"][-1]["exitReason"], "target")
        self.assertEqual(nxt["scenarios"], initial["scenarios"]+1)


if __name__ == "__main__":
    unittest.main()
