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


if __name__ == "__main__":
    unittest.main()
