"""Bounded CPU and payload baseline for the *same* portable paper study.

This is an ordinary existing CI regression, not Cloudflare CPU/plan evidence.
No external requests, real data, accounts, credentials or scheduled jobs.
"""
import statistics
import time
import unittest
from datetime import datetime

import entry_opportunity_study as study
import paper_offload_entry_pilot as pilot
from test_paper_offload_entry_pilot import inputs


class CapacityTests(unittest.TestCase):
    def test_retained_history_and_clock_boundaries(self):
        now = int(datetime.fromisoformat("2026-11-30T08:00:00+01:00").timestamp()*1000)
        state = study.seed(now-1000)
        # Exercise the actual strategy to fill its bounded recent history.
        # Six arms per episode; no synthetic alteration of real ledgers.
        for i in range(21):
            at = now + i*300000
            bundle, market = inputs(at)
            state = study.advance(state, bundle, market, at)
            self.assertIsNotNone(state["active"])
            bundle, market = inputs(at+30000, price=2604)
            state = study.advance(state, bundle, market, at+30000)
            self.assertIsNone(state["active"])
        self.assertEqual(state["episodes"], 21)
        self.assertEqual(state["completedPairs"], 21)
        self.assertEqual(len(state["recent"]), 20)
        at = now + 21*300000
        bundle, market = inputs(at)
        req = pilot.compact_request(state,bundle,market,at)
        raw = pilot.canonical(req)
        expected = study.advance(state,bundle,market,at)
        samples = []
        response_bytes = 0
        for _ in range(12):
            begin = time.process_time_ns()
            result = pilot.evaluate(pilot.decode(raw))
            encoded = pilot.canonical(result)
            samples.append((time.process_time_ns()-begin)/1e6)
            response_bytes = max(response_bytes,len(encoded))
            self.assertEqual(result["state"],expected)
            self.assertEqual(result["report"],study.brief(expected))
            self.assertFalse(result["persisted"])
            self.assertFalse(result["realOrders"])
        print("BOB_PAPER_CAPACITY_BASELINE history=20 arms=6 requests=12 "
              "requestBytes=%d responseBytes=%d medianLocalCpuMs=%.3f maxLocalCpuMs=%.3f "
              "cloudflareCpuVerified=false" % (len(raw),response_bytes,
               statistics.median(samples),max(samples)))
        # Verify actual unchanged ZoneInfo rule in winter and summer.
        for date, offset in (("2026-11-30","+01:00"),("2026-06-08","+02:00")):
            at = int(datetime.fromisoformat(date+"T08:00:00"+offset).timestamp()*1000)
            initial = study.seed(at-60000)
            b,m = inputs(at-30000)
            paused = pilot.evaluate(pilot.compact_request(initial,b,m,at-30000))["state"]
            self.assertEqual(paused["inputStatus"],"night-pause")
            b,m = inputs(at)
            opened = pilot.evaluate(pilot.compact_request(paused,b,m,at))["state"]
            self.assertEqual(opened["episodes"],1)
            self.assertEqual(opened["startedAt"],initial["startedAt"])


    def test_missing_worker_tzdata_uses_exact_pinned_iana_zone(self):
        from datetime import timezone, timedelta
        from zoneinfo import ZoneInfo, ZoneInfoNotFoundError
        import paper_offload_worker_probe as worker
        def missing(key):
            raise ZoneInfoNotFoundError(key)
        fallback = worker.probe_zoneinfo(missing)
        actual = fallback("Europe/Zurich")
        expected = ZoneInfo("Europe/Zurich")
        start = datetime(2026, 1, 1, tzinfo=timezone.utc)
        # Include every UTC hour of both 2026 DST boundaries.
        for i in range(365 * 24):
            instant = start + timedelta(hours=i)
            left, right = instant.astimezone(actual), instant.astimezone(expected)
            # PEP 495: aware datetime equality across different tzinfo instances\n            # intentionally returns False in an ambiguous hour, even with equal offsets.\n            self.assertEqual(left.replace(tzinfo=None), right.replace(tzinfo=None))\n            self.assertEqual(left.utcoffset(), right.utcoffset())\n            self.assertEqual(left.dst(), right.dst())\n            self.assertEqual(left.fold, right.fold)\n            self.assertEqual(left.timestamp(), instant.timestamp())\n            self.assertEqual(right.timestamp(), instant.timestamp())
        with self.assertRaises(ZoneInfoNotFoundError):
            fallback("UTC")
        old = study.ZoneInfo
        try:
            study.ZoneInfo = fallback
            for path, raw in worker.FIXTURES.items():
                req = pilot.decode(raw)
                state = study.advance(req["state"], req["bundle"], req["market"], req["now"])
                self.assertEqual(worker.run_probe(path)["nextStateDigest"], pilot.digest(state))
        finally:
            study.ZoneInfo = old

    def test_fixed_worker_probe_and_reference_digests(self):
        import paper_offload_worker_probe as worker
        for path, raw in worker.FIXTURES.items():
            request = pilot.decode(raw)
            expected = study.advance(request["state"], request["bundle"],
                                     request["market"], request["now"])
            status, body = worker.response_for("GET", "https://example.invalid"+path)
            self.assertEqual(status, 200)
            proof = pilot.decode(body)
            self.assertEqual(proof["nextStateDigest"], pilot.digest(expected))
            self.assertEqual(proof["reportDigest"], pilot.digest(study.brief(expected)))
            self.assertEqual(proof["inputDigest"], pilot.digest(request))
            self.assertEqual(proof["history"], 20)
            self.assertEqual(proof["arms"], 6)
            self.assertTrue(proof["active"])
            self.assertTrue(proof["syntheticOnly"])
            self.assertFalse(proof["persisted"])
            self.assertFalse(proof["realOrders"])
            self.assertFalse(proof["providerCpuVerified"])
            self.assertEqual(worker.response_for("GET", "https://example.invalid"+path),
                             (status, body))
            print("BOB_PAPER_WORKER_REFERENCE " + body.decode("ascii"))
        for method, path in (("POST", "/probe/winter"), ("GET", "/"),
                             ("GET", "/probe/winter?data=anything")):
            self.assertEqual(worker.response_for(method, "https://example.invalid"+path)[0],404)

if __name__ == "__main__":
    unittest.main()
