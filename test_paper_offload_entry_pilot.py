import copy
import json
import unittest
import subprocess
import sys
import time
from pathlib import Path
from datetime import datetime, timezone

import entry_opportunity_study as study
import paper_offload_entry_pilot as pilot


def clock(text):
    return int(datetime.fromisoformat(text).timestamp() * 1000)


def inputs(now, price=2600, direction="LONG", fresh=True):
    sign = 1 if direction == "LONG" else -1
    at = now if fresh else now - 61000
    bundle = {"spots": {"xaus": price, "is_genuine_xauusd_spot": True,
                       "spot_price_as_of": datetime.fromtimestamp(
                           at / 1000, timezone.utc).isoformat()}}
    trial = dict(version=study.VERSION, comparisonOnly=True, status="observed",
                 direction=direction, checkedAt=now, sourceAt=at,
                 barAt=(now // 300000 - 1) * 300000,
                 arms={k: dict(allowed=k != "zones",
                               plan=dict(direction=direction, entry=price,
                                         stop=price-sign*2, target=price+sign*4))
                       for k in study.ARMS})
    market = dict(ready=True, priceFresh=True, session=dict(entryAllowed=True),
                  direction=direction, price=price, dataAt=at,
                  entryOpportunityStudy=trial)
    return bundle, market


def request(state, now, price=2600, direction="LONG", fresh=True):
    bundle, market = inputs(now, price, direction, fresh)
    return dict(protocol=pilot.PROTOCOL, expectedStateDigest=pilot.digest(state),
                state=state, bundle=bundle, market=market, now=now)


class LocalLedger:
    """Minimal test double for the existing study's SQL read/write boundary."""
    def __init__(self, state):
        self.state = copy.deepcopy(state)

    def execute(self, query, params):
        if query.startswith("SELECT"):
            return self
        if query.startswith("INSERT"):
            self.state = json.loads(params[1])
            return self
        raise AssertionError(query)

    def fetchone(self):
        return (copy.deepcopy(self.state),)


class PilotTests(unittest.TestCase):
    def setUp(self):
        self.now = clock("2026-11-30T08:00:00+01:00")
        self.state = study.seed(self.now - 1000)

    def assert_parity(self, state, req):
        old = copy.deepcopy(state)
        ledger = LocalLedger(state)
        study.tick(ledger, req["bundle"], req["market"], req["now"])
        result = pilot.evaluate(pilot.decode(pilot.canonical(req)))
        self.assertEqual(result["state"], ledger.state)
        self.assertEqual(result["report"], study.report(ledger))
        self.assertEqual(result["nextStateDigest"], pilot.digest(ledger.state))
        self.assertEqual(result["previousStateDigest"], pilot.digest(old))
        self.assertEqual(state, old)
        self.assertFalse(result["persisted"])
        self.assertFalse(result["realOrders"])
        return result["state"]

    def test_long_entry_target_cost_and_replay(self):
        req = request(self.state, self.now)
        opened = self.assert_parity(self.state, req)
        self.assertEqual(opened["episodes"], 1)
        self.assertIsNotNone(opened["active"])
        replay = pilot.evaluate(request(opened, self.now))
        self.assertFalse(replay["changed"])
        closed = self.assert_parity(opened, request(opened, self.now + 30000, 2604))
        self.assertIsNone(closed["active"])
        self.assertEqual(closed["completedPairs"], 1)
        self.assertEqual(closed["arms"]["reference"]["closed"], 1)
        self.assertAlmostEqual(closed["recent"][-1]["arms"]["reference"]["netR"],
                               2 - 2600 * study.COST / 2)

    def test_short_stop(self):
        opened = self.assert_parity(self.state, request(self.state, self.now, direction="SHORT"))
        closed = self.assert_parity(opened, request(opened, self.now + 30000, 2602, "SHORT"))
        self.assertEqual(closed["recent"][-1]["arms"]["reference"]["exitReason"], "stop")
        self.assertLess(closed["recent"][-1]["arms"]["reference"]["netR"], 0)

    def test_gap_is_inconclusive_not_fabricated_exit(self):
        opened = self.assert_parity(self.state, request(self.state, self.now))
        closed = self.assert_parity(opened, request(opened, self.now + 91000, fresh=False))
        self.assertEqual(closed["inconclusivePairs"], 1)
        self.assertIsNone(closed["recent"][-1]["arms"]["reference"]["netR"])

    def test_monday_session_boundary_and_stale_input(self):
        before = self.now - 30000
        state = study.seed(before - 1000)
        paused = self.assert_parity(state, request(state, before))
        self.assertEqual(paused["inputStatus"], "night-pause")
        self.assertEqual(paused["episodes"], 0)
        stale = self.assert_parity(paused, request(paused, self.now, fresh=False))
        self.assertEqual(stale["episodes"], 0)
        resumed = self.assert_parity(stale, request(stale, self.now + 30000))
        self.assertEqual(resumed["episodes"], 1)
        self.assertEqual(resumed["startedAt"], state["startedAt"])

    def test_missing_checkpoint_mismatch_old_clock(self):
        req = request(self.state, self.now)
        for key, value in (("state", None), ("expectedStateDigest", "bad"),
                           ("protocol", "wrong"), ("now", True)):
            with self.subTest(key=key), self.assertRaises(ValueError):
                pilot.evaluate(dict(req, **{key: value}))
        opened = pilot.evaluate(req)["state"]
        with self.assertRaises(ValueError):
            pilot.evaluate(request(opened, self.now - 1))

    def test_compact_input_preserves_actual_tick_and_removes_unrelated_data(self):
        full = request(self.state, self.now)
        full["bundle"]["history"] = {"bars_by_tf": {"1m": [{"close": 2600}] * 600}}
        full["bundle"]["spots"]["unrelated"] = "excluded"
        full["market"]["otherAccount"] = "excluded"
        full["market"]["session"]["unrelated"] = "excluded"
        trial = full["market"]["entryOpportunityStudy"]
        trial["confirmationAt"] = self.now
        trial["arms"]["reference"]["gate"] = dict(deviationAtr=1.25, atr5m=2,
            signalAgeMinutes=3, barAt=trial["barAt"], setup="continuation")
        trial["arms"]["reference"]["zone"] = dict(entrySuitable=True, obstacle=None,
            weakZones=0, strongZones=1)
        small = pilot.compact_request(self.state, full["bundle"], full["market"], self.now)
        expected = pilot.evaluate(full)
        actual = pilot.evaluate(small)
        self.assertEqual(actual["state"], expected["state"])
        self.assertEqual(actual["report"], expected["report"])
        self.assertEqual(actual["nextStateDigest"], expected["nextStateDigest"])
        self.assertNotIn(b"excluded", pilot.canonical(small))
        self.assertLess(len(pilot.canonical(small)), len(pilot.canonical(full)))
        # A newer evidence schema cannot silently lose stored plan fields.
        trial["arms"]["reference"]["plan"]["newEvidence"] = "unsupported"
        with self.assertRaises(ValueError):
            pilot.compact_request(self.state, full["bundle"], full["market"], self.now)

    def test_real_process_transport_and_bounded_measurement(self):
        state = self.state
        script = Path(pilot.__file__).resolve()
        elapsed = []
        sizes = []
        # Six synthetic observations; use the actual independent Python process
        # boundary, not a mock. No secrets, network, production state or data.
        for i in range(6):
            now = self.now + i * 30000
            bundle, market = inputs(now, 2604 if i % 2 else 2600)
            full = request(state, now, 2604 if i % 2 else 2600)
            compact = pilot.compact_request(state, bundle, market, now)
            raw = pilot.canonical(compact)
            started = time.perf_counter_ns()
            response = subprocess.run([sys.executable, str(script)], input=raw,
                capture_output=True, timeout=10, check=True)
            elapsed.append((time.perf_counter_ns()-started)/1_000_000)
            actual = pilot.decode(response.stdout.rstrip(b"\\n"))
            expected = pilot.evaluate(full)
            self.assertEqual(actual["state"], expected["state"])
            self.assertEqual(actual["report"], expected["report"])
            self.assertEqual(actual["nextStateDigest"], expected["nextStateDigest"])
            self.assertFalse(actual["persisted"])
            self.assertFalse(actual["realOrders"])
            sizes.append(len(raw))
            state = actual["state"]
        rejected = subprocess.run([sys.executable, str(script)], input=b'{"x":NaN}',
            capture_output=True, timeout=10)
        self.assertEqual(rejected.returncode, 2)
        self.assertEqual(rejected.stdout, b"")
        print("BOB_PAPER_PROCESS_PROOF matched=6/6 maxRequestBytes=%d maxRoundtripMs=%.3f"
              % (max(sizes), max(elapsed)))

    def test_bounded_strict_json(self):
        for raw in (b'{"x":1,"x":2}', b'{"x":NaN}', b' ' * (pilot.MAX_BYTES + 1)):
            with self.subTest(length=len(raw)), self.assertRaises(ValueError):
                pilot.decode(raw)


if __name__ == "__main__":
    unittest.main()
