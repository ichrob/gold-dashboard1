"""Isolated physical PostgreSQL comparison for #2310 / #1001.
No production schema, no live data, no new schedule. Measures statement WAL,
not production RAM. Existing CI service only.
"""
import copy
import hashlib
import json
import os
import unittest
import uuid
from datetime import datetime
from unittest.mock import patch

import confirmed_scenario_shadow as shadow


def synthetic_history():
    start = int(datetime.fromisoformat("2026-11-30T08:00:00+01:00").timestamp()*1000)
    state = shadow.seed(start-1000)
    def source(bundle, now, modeled=False):
        return dict(available=True, estimated=False, price=bundle["price"], at=now)

    def step(old, now, price=2600., side="NEUTRAL", profiles=None):
        bundle = dict(price=price)
        market = dict(ready=True, priceFresh=True, direction=side,
                      analysisBarAt=now, dataAt=now, price=price)
        with patch.object(shadow.timing, "source", side_effect=source), patch.object(
                shadow, "original_atr", return_value=(1., None)):
            return shadow.advance(old, bundle, market, now, profiles or {})
    for i in range(20):
        now = start+i*300000
        profiles = {}
        for j in range(8):
            reason = "".join(hashlib.sha256(f"{i}:{j}:{k}".encode()).hexdigest()
                             for k in range(4))[:240]
            profiles[f"synthetic{j}"] = dict(capital=1000., exposure=.5,
                                             blocked=True, reason=reason, observedAt=now)
        state = step(state, now, side="LONG", profiles=profiles)
        state = step(state, now+30000)
        state = step(state, now+60000, price=2604.)
    return state, step, start+20*300000, profiles


def body(state):
    data = copy.deepcopy(state)
    del data["checkedAt"]
    return data


@unittest.skipUnless(os.environ.get("GITHUB_ACTIONS") == "true"
                     and os.environ.get("BOB_TEST_DATABASE_URL"),
                     "isolated PostgreSQL CI only")
class ShadowPersistenceProof(unittest.TestCase):
    def test_physical_heartbeat_wal_and_reconstruction(self):
        import psycopg
        from psycopg import sql
        from psycopg.conninfo import conninfo_to_dict
        from psycopg.types.json import Jsonb

        dsn = os.environ["BOB_TEST_DATABASE_URL"]
        self.assertNotEqual(dsn, os.environ.get("DATABASE_URL"))
        info = conninfo_to_dict(dsn)
        self.assertIn(info.get("host"), ("localhost", "127.0.0.1", "::1"))
        self.assertEqual(info.get("dbname"), "bob_auth_test")
        state, step, now, profiles = synthetic_history()
        self.assertEqual(len(state["recent"]), 20)
        self.assertEqual(state["active"], [])
        self.assertEqual(state["scenarios"], 20)
        ns = "paper_shadow_ci_" + uuid.uuid4().hex
        full = sql.Identifier(ns, "full_state")
        split = sql.Identifier(ns, "split_state")

        def update_wal(conn, statement, args):
            plan = conn.execute(sql.SQL("EXPLAIN (ANALYZE, WAL, FORMAT JSON, "
                                        "TIMING OFF) ") + statement, args).fetchone()[0]
            root = plan[0]["Plan"]
            self.assertGreater(root["WAL Records"], 0)
            return root["WAL Bytes"]

        def read_pair(conn):
            a = conn.execute(sql.SQL("SELECT payload FROM {} WHERE id=1").format(full)).fetchone()[0]
            p, at = conn.execute(sql.SQL("SELECT payload, checked_at FROM {} WHERE id=1").format(split)).fetchone()
            self.assertNotIn("checkedAt", p)
            p["checkedAt"] = at
            self.assertEqual(a, p)
            return p

        def verify_reader_and_restore(expected):
            # Exercise the unchanged public report against both storage shapes.
            # Temporary views shadow the original table name only in the local
            # CI connections. No source code or production reader is altered.
            name = sql.Identifier("bob_confirmed_scenario_shadow")
            with psycopg.connect(dsn) as reader:
                reader.execute(sql.SQL("CREATE TEMP VIEW {} AS SELECT {} AS id, "
                                       "payload FROM {} WHERE id=1").format(
                                           name, sql.Literal(shadow.VERSION), full))
                original_report = shadow.report(reader)
                reader.execute(sql.SQL("DROP VIEW {}").format(name))
                reader.execute(sql.SQL("CREATE TEMP VIEW {} AS SELECT {} AS id, "
                                       "payload || jsonb_build_object('checkedAt',checked_at) "
                                       "AS payload FROM {} WHERE id=1").format(
                                           name, sql.Literal(shadow.VERSION), split))
                self.assertEqual(shadow.report(reader), original_report)
                checkpoint = reader.execute(sql.SQL("SELECT payload FROM {}").format(
                    name)).fetchone()[0]
                self.assertEqual(checkpoint, expected)
            encoded = json.dumps(checkpoint, sort_keys=True, separators=(",", ":"),
                                 allow_nan=False).encode("utf-8")
            expected_digest = hashlib.sha256(encoded).hexdigest()
            # Restore a detached serialized checkpoint into independent temporary
            # storage with no access to the original rows through the new reader.
            restored = json.loads(encoded)
            with psycopg.connect(dsn) as target:
                target.execute("CREATE TEMP TABLE shadow_restore_ci "
                               "(id text PRIMARY KEY, payload jsonb NOT NULL, "
                               "checked_at bigint NOT NULL)")
                target.execute("INSERT INTO shadow_restore_ci VALUES(%s,%s,%s)",
                               (shadow.VERSION, Jsonb(body(restored)), restored["checkedAt"]))
                target.execute(sql.SQL("CREATE TEMP VIEW {} AS SELECT id, "
                                       "payload || jsonb_build_object('checkedAt',checked_at) "
                                       "AS payload FROM shadow_restore_ci").format(name))
                state_read = target.execute(sql.SQL("SELECT payload FROM {}").format(
                    name)).fetchone()[0]
                encoded_read = json.dumps(state_read, sort_keys=True, separators=(",", ":"),
                                          allow_nan=False).encode("utf-8")
                self.assertEqual(hashlib.sha256(encoded_read).hexdigest(), expected_digest)
                self.assertEqual(state_read, expected)
                self.assertEqual(shadow.report(target), original_report)
            return state_read

        def toast_bytes(conn, name):
            return conn.execute("SELECT pg_relation_size(reltoastrelid) FROM pg_class "
                                "WHERE oid=%s::regclass", (ns+"."+name,)).fetchone()[0]

        with psycopg.connect(dsn, autocommit=True) as conn:
            conn.execute(sql.SQL("CREATE SCHEMA {}").format(sql.Identifier(ns)))
            try:
                conn.execute(sql.SQL("CREATE TABLE {} (id integer PRIMARY KEY, payload jsonb NOT NULL)").format(full))
                conn.execute(sql.SQL("CREATE TABLE {} (id integer PRIMARY KEY, payload jsonb NOT NULL, "
                                     "checked_at bigint NOT NULL)").format(split))
                conn.execute(sql.SQL("INSERT INTO {} VALUES(1,%s)").format(full), (Jsonb(state),))
                conn.execute(sql.SQL("INSERT INTO {} VALUES(1,%s,%s)").format(split),
                             (Jsonb(body(state)),state["checkedAt"]))
                self.assertEqual(read_pair(conn),state)
                before = [toast_bytes(conn,n) for n in ("full_state","split_state")]
                self.assertTrue(all(n>0 for n in before), "fixture must exercise TOAST")
                full_wal = split_wal = 0
                for i in range(60):
                    nxt = step(state, now+i*30000)
                    self.assertEqual(body(nxt),body(state))
                    full_wal += update_wal(conn,sql.SQL("UPDATE {} SET payload=%s WHERE id=1").format(full),
                                           (Jsonb(nxt),))
                    split_wal += update_wal(conn,sql.SQL("UPDATE {} SET checked_at=%s WHERE id=1").format(split),
                                            (nxt["checkedAt"],))
                    self.assertEqual(read_pair(conn),nxt)
                    state = nxt
                after = [toast_bytes(conn,n) for n in ("full_state","split_state")]
                self.assertGreater(full_wal,split_wal)
                print("BOB_SHADOW_PHYSICAL_WAL cycles=60 full_bytes=%d split_bytes=%d "
                      "full_toast_before=%d split_toast_before=%d full_toast_after=%d "
                      "split_toast_after=%d reconstructed=60/60 production_ram_verified=false"
                      % (full_wal,split_wal,*before,*after))

                # Real strategy transitions, not just fabricated timestamps.
                t = state["checkedAt"]+30000
                for at, price, side in ((t,2600.,"LONG"),(t+30000,2600.,"NEUTRAL"),
                                        (t+60000,2604.,"NEUTRAL"),(t+90000,2600.,"SHORT"),
                                        (t+210000,2600.,"NEUTRAL")):
                    nxt = step(state, at, price, side, profiles)
                    self.assertNotEqual(body(nxt),body(state))
                    with conn.transaction():
                        conn.execute(sql.SQL("UPDATE {} SET payload=%s WHERE id=1").format(full),(Jsonb(nxt),))
                        conn.execute(sql.SQL("UPDATE {} SET payload=%s,checked_at=%s WHERE id=1").format(split),
                                     (Jsonb(body(nxt)),nxt["checkedAt"]))
                        self.assertEqual(read_pair(conn),nxt)
                    state = nxt
                    if at == t+30000:
                        self.assertTrue(any(c["status"] == "open" for c in state["active"]))
                        restored_open = verify_reader_and_restore(state)
                        self.assertEqual(step(restored_open, t+60000, 2604.),
                                         step(state, t+60000, 2604.))
                self.assertEqual(state["recent"][-1]["exitReason"],"observation-gap")
                verify_reader_and_restore(state)
                print("BOB_SHADOW_READER_RESTORE original_report=identical active_checkpoint=verified "
                      "closed_checkpoint=verified next_transition=identical external_restore_verified=false")
                self.assertEqual(step(state,state["checkedAt"]),state)
                self.assertEqual(step(state,state["checkedAt"]-1),state)
                with psycopg.connect(dsn) as restart:
                    self.assertEqual(read_pair(restart),state)
                print("BOB_SHADOW_PHYSICAL_PARITY transitions=5 restart=verified replay=unchanged")
            finally:
                conn.execute(sql.SQL("DROP TABLE IF EXISTS {}, {}").format(full,split))
                conn.execute(sql.SQL("DROP SCHEMA {}").format(sql.Identifier(ns)))


if __name__ == "__main__":
    unittest.main()
