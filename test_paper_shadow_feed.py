import json
import unittest

import confirmed_scenario_shadow as shadow
import independent_intraday_paper as intraday
from paper_offload_entry_pilot import digest
from paper_offload_simulation_tick import evaluate
from paper_shadow_feed import packet
from test_independent_intraday_paper import NOW, fixture, next_spot


class PostCommitPacketTests(unittest.TestCase):
    def test_projected_input_matches_committed_models(self):
        bundle, market = fixture()
        for model, family in ((intraday, "independent-intraday"), (shadow, "confirmed-scenario")):
            profile = {} if model is shadow else None
            args = (profile,) if model is shadow else ()
            old = model.advance(model.seed(NOW-30000), bundle, market, NOW, *args)
            when = NOW + 30000
            nxt = next_spot(bundle, when, bundle["spots"]["xaus"] + .25)
            nxt["privateExtra"] = "must-not-leave"
            market["privateExtra"] = "must-not-leave"
            state = model.advance(old, nxt, market, when, *args)
            _, at, raw, expected = packet(family, (old, state, when, profile), nxt, market)
            self.assertNotIn(b"must-not-leave", raw)
            self.assertEqual(at, when)
            self.assertEqual(expected, digest(state))
            self.assertEqual(evaluate(json.loads(raw))["nextStateDigest"], expected)

    def test_independent_native_five_minute_fallback_reaches_worker(self):
        import rapid_leverage_study as rapid
        bundle, market = fixture()
        bundle["history"]["bars_by_tf"]["1m"] = []
        old = intraday.advance(intraday.seed(NOW-30000), bundle, market, NOW)
        now = NOW + 30000
        state = intraday.advance(old, bundle, market, now)
        _, _, raw, expected = packet("independent-intraday", (old, state, now, None), bundle, market)
        request = json.loads(raw)
        local_bars, error = rapid.original_five_minute_bars(bundle, now)
        self.assertIsNone(error)
        self.assertEqual(rapid.original_five_minute_bars(request["bundle"], now), (local_bars, None))
        self.assertEqual(evaluate(request)["nextStateDigest"], expected)
