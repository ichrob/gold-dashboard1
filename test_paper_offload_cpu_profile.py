"""Bounded offline profiling of the actual two paper models (#2310/#2379).

Uses synthetic original-shaped fixtures only; no provider, DB, deployment, or
trade calls. CPU on the CI runner is not a Cloudflare Free CPU measurement.
"""
import copy
import cProfile
import hashlib
import json
import os
import pstats
import statistics
import time
import unittest
from datetime import datetime, timezone
from unittest.mock import patch

import confirmed_scenario_shadow as shadow
import independent_intraday_paper as intraday
from paper_offload_entry_pilot import canonical, decode, digest, MAX_BYTES
from paper_offload_simulation_tick import advance_checked
from test_independent_intraday_paper import NOW, fixture, next_spot


def shifted_fixture(now):
    bundle, market = fixture()
    for rows in bundle["history"]["bars_by_tf"].values():
        for bar in rows:
            bar["openTime"] += now - NOW
    bundle["spots"]["spot_price_as_of"] = datetime.fromtimestamp(
        now / 1000, timezone.utc).isoformat()
    market["dataAt"] = now
    return bundle, market


def mature_snapshot(model):
    state = model.seed(NOW - 30000)
    profiles = {}
    # All eight classic and five separate proxy profiles: synthetic capital
    # and reasons, never real user data.
    if model is shadow:
        profiles = {"profiles": {
            f"synthetic-{i}": dict(capital=800. + 200*i, exposure=.5,
                                  blocked=False, reason=f"fixture-{i}",
                                  observedAt=NOW)
            for i in range(13)}}
    for i in range(20):
        now = NOW + i * 300000
        bundle, market = shifted_fixture(now)
        if model is shadow:
            market.update(direction="LONG", analysisBarAt=now,
                          price=bundle["spots"]["xaus"])
        state = model.advance(state, bundle, market, now, **profiles)
        price = bundle["spots"]["xaus"]
        for delta, quote in ((30000, price+.1), (60000, price+25)):
            state = model.advance(state, next_spot(bundle, now+delta, quote),
                                  market, now+delta, **profiles)
    now = NOW + 20*300000
    bundle, market = shifted_fixture(now)
    if model is shadow:
        market.update(direction="LONG", analysisBarAt=now,
                      price=bundle["spots"]["xaus"])
    return dict(protocol="bob-paper-tick-v1", state=state,
                expectedStateDigest=digest(state), now=now, market=market,
                bundle=bundle, **profiles)


def json_tree_clone(value):
    """Candidate only: faster recursion for JSON-native private-worker trees.

    No replacement of the production copy contract. JSON trees have no alias
    or cycle identity to preserve; anything else uses the standard copier.
    """
    kind = type(value)
    if kind is dict:
        return {k: json_tree_clone(v) for k, v in value.items()}
    if kind is list:
        return [json_tree_clone(v) for v in value]
    if kind in (str, int, float, bool, type(None)):
        return value
    return copy.deepcopy(value)


class CopyCandidate:
    deepcopy = staticmethod(json_tree_clone)

    def __getattr__(self, name):
        return getattr(copy, name)


def cpu_us(fn):
    start = time.process_time_ns()
    value = fn()
    return value, (time.process_time_ns()-start)/1000


def median_times(rows):
    return {k: round(statistics.median(row[k] for row in rows), 1)
            for k in rows[0]}


def measured_tick(model, snapshot, saved, candidate=False):
    """Mirror private Worker phases, including envelope decoding and hashes."""
    durations = {}
    packet = json.dumps(dict(snapshot=snapshot, saved=saved))
    envelope, durations["envelope"] = cpu_us(lambda: json.loads(packet))
    req, durations["decode_snapshot"] = cpu_us(
        lambda: decode(envelope["snapshot"].encode("utf-8")))
    previous, durations["decode_saved"] = cpu_us(
        lambda: decode(envelope["saved"].encode("utf-8")))
    req["state"] = previous
    # Checkpoint validation and predecessor hashing stay in advance_checked.
    if candidate:
        with patch.object(model, "copy", CopyCandidate()):
            state, durations["checked_advance"] = cpu_us(lambda: advance_checked(req))
    else:
        state, durations["checked_advance"] = cpu_us(lambda: advance_checked(req))
    raw, durations["encode_state"] = cpu_us(lambda: canonical(state))
    response, durations["digest_and_response"] = cpu_us(lambda: canonical(dict(
        stateJson=raw.decode("utf-8"), nextStateDigest=hashlib.sha256(raw).hexdigest(),
        realOrders=False)))
    return response, durations


class FullStateCpuProfile(unittest.TestCase):
    def test_full_checkpoint_phase_profile_and_clone_candidate(self):
        for model in (shadow, intraday):
            with self.subTest(model=model.VERSION):
                request = mature_snapshot(model)
                # Roundtrip through the actual strict JSON boundary before
                # comparing the private runtime, not Python object identity.
                snapshot = canonical(request).decode("utf-8")
                saved = canonical(request["state"]).decode("utf-8")
                self.assertLess(len(snapshot), MAX_BYTES)
                if model is shadow:
                    self.assertEqual(len(request["state"]["recent"]), 20)
                    self.assertEqual(len(request["profiles"]), 13)
                else:
                    self.assertEqual(set(request["state"]["accounts"]), set(intraday.PROFILES))
                baseline, _ = measured_tick(model, snapshot, saved)
                candidate, _ = measured_tick(model, snapshot, saved, candidate=True)
                self.assertEqual(candidate, baseline)
                rows = [[], []]
                # Alternating order to avoid attributing warm-up to a candidate.
                for i in range(8):
                    for index in (0, 1) if i % 2 == 0 else (1, 0):
                        result, timing = measured_tick(model, snapshot, saved, bool(index))
                        self.assertEqual(result, baseline)
                        rows[index].append(timing)
                # One separately instrumented run; its timing is not used in
                # the above uninstrumented CPU comparison.
                profiler = cProfile.Profile()
                profiler.enable()
                result, _ = measured_tick(model, snapshot, saved)
                profiler.disable()
                self.assertEqual(result, baseline)
                top = sorted(pstats.Stats(profiler).stats.items(),
                             key=lambda pair: pair[1][3], reverse=True)[:12]
                hotspots = [{"name": os.path.basename(key[0])+":"+key[2],
                             "calls": value[1], "cumulative_ms": round(1000*value[3], 3)}
                            for key, value in top]
                self.assertEqual(canonical(request).decode("utf-8"), snapshot)
                print("BOB_PAPER_CPU_PHASE "+json.dumps(dict(
                    model=model.VERSION, synthetic=True, providerVerified=False,
                    snapshotBytes=len(snapshot), checkpointBytes=len(saved),
                    baselineMedianUs=median_times(rows[0]),
                    cloneMedianUs=median_times(rows[1]), hotspots=hotspots,
                    exactResponseMatches=18), sort_keys=True))

                # Independently check accepted, missing-minute fallback, and
                # later observation with a source gap; no altered thresholds.
                for kind in ("missing-minute", "gap"):
                    req = decode(snapshot.encode("utf-8"))
                    if kind == "missing-minute":
                        req["bundle"]["history"]["bars_by_tf"].pop("1m")
                    else:
                        req["now"] += 120000
                    raw = canonical(req).decode("utf-8")
                    old, _ = measured_tick(model, raw, saved)
                    new, _ = measured_tick(model, raw, saved, candidate=True)
                    self.assertEqual(old, new)


class TickLocalContinuationParity(unittest.TestCase):
    def test_full_state_same_tick_reuse_and_restart_parity(self):
        request = mature_snapshot(intraday)
        raw = canonical(request)
        previous = None
        # Same complete original-shaped snapshot, missing minutes, restored
        # snapshot and a later clock/gap. Each invocation is independent.
        for case in ("complete", "missing-minute", "restored", "gap"):
            req = decode(raw)
            if case == "missing-minute":
                req["bundle"]["history"]["bars_by_tf"].pop("1m")
            elif case == "gap":
                req["now"] += 120000
            before = canonical(req)
            with patch.object(intraday, "_continuation_context",
                              wraps=intraday._continuation_context) as old_context:
                old, old_us = cpu_us(lambda: advance_checked(req))
            with patch.object(intraday, "_continuation_context",
                              wraps=intraday._continuation_context) as new_context:
                new, new_us = cpu_us(lambda: advance_checked(
                    req, reuse_signal_context=True))
            self.assertEqual(canonical(old), canonical(new))
            self.assertEqual(canonical(req), before)
            self.assertLessEqual(new_context.call_count, 1)
            self.assertLessEqual(new_context.call_count, old_context.call_count)
            if case == "complete":
                self.assertGreater(old_context.call_count, 1)
                self.assertEqual(new_context.call_count, 1)
                previous = canonical(new)
            elif case == "restored":
                self.assertEqual(canonical(new), previous)
            print("BOB_PAPER_CONTEXT_PARITY "+json.dumps(dict(
                case=case, referenceCalls=old_context.call_count,
                sharedCalls=new_context.call_count, exact=True,
                referenceCpuUs=round(old_us,1), sharedCpuUs=round(new_us,1),
                providerVerified=False), sort_keys=True))
        # Serialize/reload the resulting checkpoint before the next original
        # observation, without reseeding or relying on any process-global cache.
        nxt = decode(raw)
        nxt["state"] = decode(previous)
        nxt["expectedStateDigest"] = digest(nxt["state"])
        nxt["now"] += 30000
        nxt["bundle"] = next_spot(nxt["bundle"], nxt["now"],
                                  nxt["bundle"]["spots"]["xaus"])
        self.assertEqual(canonical(advance_checked(nxt)),
                         canonical(advance_checked(nxt, reuse_signal_context=True)))

    def test_epoch_cutoffs_and_ema_policies_remain_per_account(self):
        req = mature_snapshot(intraday)
        cache = {}
        for name in intraday.PROFILES:
            for cutoff in (None, req["now"]-120000, req["now"]):
                args = (req["bundle"], req["now"], name)
                self.assertEqual(intraday._signals(*args, not_before=cutoff),
                    intraday._signals(*args, not_before=cutoff,
                                      signal_context=cache))
        self.assertIn("continuation", cache)


if __name__ == "__main__":
    unittest.main()
