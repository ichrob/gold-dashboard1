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


class SenderDeadlineTests(unittest.TestCase):
    def test_render_never_prepares_or_sends_with_retained_valid_opt_in(self):
        import os
        from unittest.mock import patch
        import paper_shadow_feed as feed
        item = ("confirmed-scenario", 1000, b"{}", "a"*64)
        for key in ("RENDER", "RENDER_SERVICE_ID", "RENDER_EXTERNAL_URL"):
            for value in ("", "synthetic-present"):
                with self.subTest(key=key, value=value), patch.dict(os.environ, {
                        key: value, "BOB_SIMULATION_PAUSED": "0",
                        "BOB_PAPER_SHADOW_COMPARE_UNTIL": "100",
                        "BOB_PAPER_COMPARE_TOKEN": "synthetic-token"}, clear=True), patch.object(
                        feed.time, "time", return_value=99), patch.object(feed, "packet") as packet, patch.object(
                        feed, "_pending") as pending, patch.object(feed.threading, "Thread") as thread, patch.object(
                        feed, "build_opener") as opener:
                    self.assertFalse(feed.enabled())
                    feed.submit([("confirmed-scenario", ())], {}, {})
                    self.assertEqual(feed.deliver(item), "skipped-disabled")
                    packet.assert_not_called()
                    pending.put_nowait.assert_not_called()
                    thread.assert_not_called()
                    opener.assert_not_called()

    def test_paused_or_expired_queue_never_opens_network(self):
        import os
        from unittest.mock import patch
        import paper_shadow_feed as feed
        item = ("confirmed-scenario", 1000, b"{}", "a"*64)
        for paused, now in (("1", 99), ("0", 100), ("0", 101)):
            with self.subTest(paused=paused, now=now), patch.dict(os.environ, {
                    "BOB_SIMULATION_PAUSED": paused,
                    "BOB_PAPER_SHADOW_COMPARE_UNTIL": "100",
                    "BOB_PAPER_COMPARE_TOKEN": "synthetic-token"}, clear=True), patch.object(
                    feed.time, "time", return_value=now), patch.object(feed, "build_opener") as opener:
                self.assertFalse(feed.enabled())
                self.assertEqual(feed.deliver(item), "skipped-disabled")
                opener.assert_not_called()

    def test_deadline_crossed_during_request_setup(self):
        import os
        from unittest.mock import patch
        import paper_shadow_feed as feed
        item = ("confirmed-scenario", 1000, b"{}", "a"*64)
        with patch.dict(os.environ, {"BOB_SIMULATION_PAUSED": "0",
                "BOB_PAPER_SHADOW_COMPARE_UNTIL": "100",
                "BOB_PAPER_COMPARE_TOKEN": "synthetic-token"}, clear=True), patch.object(
                feed.time, "time", side_effect=[99, 100]), patch.object(feed, "build_opener") as opener:
            self.assertEqual(feed.deliver(item), "skipped-disabled")
            opener.return_value.open.assert_not_called()

    def test_current_window_preserves_original_confirmation(self):
        import os
        from unittest.mock import patch
        import paper_shadow_feed as feed
        item = ("confirmed-scenario", 1000, b"{}", "a"*64)
        with patch.dict(os.environ, {"BOB_SIMULATION_PAUSED": "0",
                "BOB_PAPER_SHADOW_COMPARE_UNTIL": "100",
                "BOB_PAPER_COMPARE_TOKEN": "synthetic-token"}, clear=True), patch.object(
                feed.time, "time", return_value=99), patch.object(feed, "build_opener") as opener:
            response = opener.return_value.open.return_value.__enter__.return_value
            response.read.return_value = json.dumps(dict(status="matched", checkedAt=1000,
                                                        nextDigest="a"*64)).encode()
            self.assertEqual(feed.deliver(item), "matched")
            opener.return_value.open.assert_called_once()
