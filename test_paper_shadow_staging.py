"""Offline checkpoint staging regression; no live source or D1 access."""
import importlib.util
import json
import sqlite3
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent
spec = importlib.util.spec_from_file_location(
    "stage_shadow_checkpoint", ROOT / "ops/paper-offload/stage_shadow_checkpoint.py")
stage = importlib.util.module_from_spec(spec)
spec.loader.exec_module(stage)


def state(at=104):
    return dict(version=stage.VERSION, realOrders=False, startedAt=100,
                checkedAt=at, active=[], recent=[], profiles={},
                lastBars={}, scenarios=0, capacityRejected=0)


class ShadowStaging(unittest.TestCase):
    def setUp(self):
        self.db = sqlite3.connect(":memory:")
        self.db.row_factory = sqlite3.Row
        self.addCleanup(self.db.close)
        # Use the actual proposed D1 schema in a local SQLite instance.
        source = (ROOT / "ops/paper-offload/confirmed-shadow-d1.mjs").read_text()
        self.db.execute(source.split("export const schema = `", 1)[1].split("`;", 1)[0])

    def query(self, sql, params):
        return [dict(row) for row in self.db.execute(sql, params).fetchall()]

    def test_replay_and_exact_checkpoint(self):
        raw = json.dumps(state())
        first = stage.stage(raw, self.query)
        self.assertTrue(first["fullStateVerified"])
        self.assertEqual(first["revision"], 1)
        self.assertEqual(stage.stage(raw, self.query), first)
        nxt = state(105)
        nxt["active"] = [{"direction": "LONG", "entrySpot": 3661.125}]
        second = stage.stage(json.dumps(nxt), self.query)
        self.assertEqual(second["revision"], 2)
        row = self.query(stage.READ, [stage.SLOT])[0]
        restored = json.loads(row["payload"])
        restored["checkedAt"] = row["checked_at"]
        self.assertEqual(restored, nxt)
        with self.assertRaises(ValueError):
            stage.stage(raw, self.query)
        changed = dict(nxt, scenarios=1)
        with self.assertRaises(ValueError):
            stage.stage(json.dumps(changed), self.query)
        self.assertEqual(self.query(stage.READ, [stage.SLOT]), [row])
        self.db.execute("UPDATE bob_confirmed_shadow_state_v1 SET owner_epoch=2")
        with self.assertRaises(ValueError):
            stage.stage(json.dumps(state(106)), self.query)
        self.assertEqual(self.query(stage.READ, [stage.SLOT])[0]["checked_at"], 105)

    def test_newer_clock_cannot_reset_start_or_counters(self):
        initial = dict(state(), scenarios=5, capacityRejected=2)
        stage.stage(json.dumps(initial), self.query)
        original = self.query(stage.READ, [stage.SLOT])
        for candidate in (
                dict(initial, checkedAt=105, startedAt=101),
                dict(initial, checkedAt=105, scenarios=4),
                dict(initial, checkedAt=105, capacityRejected=1),
                dict(initial, checkedAt=105, scenarios=-1),
                dict(initial, checkedAt=105, capacityRejected=2**53)):
            with self.subTest(candidate=candidate):
                with self.assertRaises(ValueError):
                    stage.stage(json.dumps(candidate), self.query)
                self.assertEqual(self.query(stage.READ, [stage.SLOT]), original)
        valid = dict(initial, checkedAt=106, scenarios=6, capacityRejected=3)
        result = stage.stage(json.dumps(valid), self.query)
        self.assertTrue(result["fullStateVerified"])
        self.assertEqual(result["revision"], 2)

    def test_bad_input_never_reaches_writer(self):
        def forbidden(*args):
            self.fail("malformed checkpoint reached storage")
        good = json.dumps(state())
        bad = [good.replace('"checkedAt": 104', '"checkedAt": 104, "checkedAt": 105'),
               json.dumps(dict(state(), profiles={"p": {"cost": float("nan")}})),
               json.dumps(dict(state(), profiles={"p": {"cost": float("inf")}})),
               json.dumps(dict(state(), realOrders=True)),
               json.dumps(dict(state(), checkedAt=True)),
               json.dumps(dict(state(), checkedAt=99))]
        for raw in bad:
            with self.subTest(raw=raw):
                with self.assertRaises(ValueError):
                    stage.stage(raw, forbidden)
        self.assertEqual(self.query(stage.READ, [stage.SLOT]), [])

    def test_cross_runtime_numbers_preserve_precision_before_write(self):
        def forbidden(*args):
            self.fail("lossy checkpoint reached storage")
        good = state()
        for bad in ("9007199254740993", "1e309", "1e-400",
                    "123.123456789012345678901234"):
            raw = json.dumps(dict(good, profiles={"p": {"netEur": "NUMBER"}}))
            raw = raw.replace('"NUMBER"', bad)
            with self.subTest(value=bad):
                with self.assertRaises(ValueError):
                    stage.stage(raw, forbidden)
        good["profiles"] = {"p": {"netEur": -36.34,
                                  "lastObservedAt": 1796038209594.7107,
                                  "blocked": False, "closed": 12}}
        proof = stage.stage(json.dumps(good), self.query)
        self.assertTrue(proof["fullStateVerified"])

    def test_readback_must_distinguish_boolean_from_numeric_zero(self):
        good = dict(state(), profiles={"p": {"blocked": False, "closed": 1}})
        def corrupted_readback(sql, params):
            rows = self.query(sql, params)
            if sql == stage.READ:
                body = json.loads(rows[0]["payload"])
                body["profiles"]["p"]["blocked"] = 0
                rows[0]["payload"] = json.dumps(body)
            return rows
        with self.assertRaisesRegex(ValueError, "full checkpoint comparison failed"):
            stage.stage(json.dumps(good), corrupted_readback)
        self.assertTrue(stage.stage(json.dumps(good), self.query)["fullStateVerified"])


if __name__ == "__main__":
    unittest.main()
