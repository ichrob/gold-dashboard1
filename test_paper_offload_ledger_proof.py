"""PostgreSQL transport/ledger proof using synthetic checkpoints only.

Not a production migration. Session-local temporary table; no connection
factory, no persistent schema, no remote provider or live account writes.
The additional disposable CI schema tests committed cross-session fencing;
actual cross-host/provider ownership handoff remains a separate requirement.
"""
import copy
import os
import unittest
import uuid

import paper_offload_entry_pilot as pilot
import entry_opportunity_study as study
from test_paper_offload_entry_pilot import clock, request

DDL = """
CREATE TEMP TABLE bob_paper_offload_proof (
  id text PRIMARY KEY,
  revision bigint NOT NULL CHECK(revision >= 0),
  owner_epoch bigint NOT NULL CHECK(owner_epoch > 0),
  digest text NOT NULL,
  canonical_state text NOT NULL
) ON COMMIT DROP
"""


def read(conn, namespace="pg_temp"):
    from psycopg import sql
    row = conn.execute(
        sql.SQL("SELECT revision,owner_epoch,digest,canonical_state "
                "FROM {} WHERE id=%s").format(
                    sql.Identifier(namespace, "bob_paper_offload_proof")), (study.VERSION,)
    ).fetchone()
    if row is None:
        raise ValueError("missing-checkpoint")
    revision, epoch, digest, raw = row
    state = pilot.decode(raw.encode("ascii"))
    if pilot.digest(state) != digest:
        raise ValueError("corrupt-checkpoint")
    return revision, epoch, digest, state


def apply(conn, revision, epoch, req, response, namespace="pg_temp"):
    from psycopg import sql
    # This proof independently recomputes the expected response locally.
    # Production authentication and parity admission must be specified first;
    # the proof is not evidence of reduced local CPU.
    expected = pilot.evaluate(req)
    if response != expected or pilot.digest(response) != pilot.digest(expected):
        raise ValueError("response-mismatch")
    if not response["changed"]:
        return False
    raw = pilot.canonical(response["state"]).decode("ascii")
    return conn.execute(
        sql.SQL("UPDATE {} SET revision=revision+1,digest=%s,canonical_state=%s "
                "WHERE id=%s AND revision=%s AND owner_epoch=%s AND digest=%s "
                "RETURNING revision").format(
                    sql.Identifier(namespace, "bob_paper_offload_proof")),
        (response["nextStateDigest"], raw, study.VERSION,
         revision, epoch, response["previousStateDigest"]),
    ).fetchone() is not None


@unittest.skipUnless(os.environ.get("BOB_TEST_DATABASE_URL")
                     and os.environ.get("GITHUB_ACTIONS") == "true",
                     "isolated PostgreSQL CI only")
class PaperOffloadLedgerProof(unittest.TestCase):
    def test_fenced_checkpoint_and_rollback(self):
        import psycopg
        dsn = os.environ["BOB_TEST_DATABASE_URL"]
        self.assertNotEqual(dsn, os.environ.get("DATABASE_URL"))
        now = clock("2026-11-30T08:00:00+01:00")
        state = study.seed(now - 1000)
        with psycopg.connect(dsn) as conn:
            conn.execute(DDL)
            with self.assertRaises(ValueError):
                read(conn)
            conn.execute(
                "INSERT INTO pg_temp.bob_paper_offload_proof VALUES(%s,0,1,%s,%s)",
                (study.VERSION, pilot.digest(state), pilot.canonical(state).decode("ascii")))
            rev, epoch, before, saved = read(conn)
            self.assertEqual(saved, state)
            req = request(saved, now)
            result = pilot.evaluate(req)
            self.assertFalse(apply(conn, rev, epoch+1, req, result))
            self.assertEqual(read(conn)[2], before)
            self.assertTrue(apply(conn, rev, epoch, req, result))
            self.assertFalse(apply(conn, rev, epoch, req, result))  # duplicate
            rev, epoch, new_digest, saved = read(conn)
            self.assertEqual(rev, 1)
            self.assertEqual(saved["episodes"], 1)
            self.assertEqual(saved["startedAt"], state["startedAt"])
            self.assertEqual(saved, result["state"])
            exit_req = request(saved, now + 30000, 2604)
            exit_result = pilot.evaluate(exit_req)
            tampered = copy.deepcopy(exit_result)
            tampered["state"]["completedPairs"] = 99
            with self.assertRaises(ValueError):
                apply(conn, rev, epoch, exit_req, tampered)
            with self.assertRaises(RuntimeError):
                with conn.transaction():
                    self.assertTrue(apply(conn, rev, epoch, exit_req, exit_result))
                    raise RuntimeError("simulated lost transaction")
            self.assertEqual(read(conn)[2], new_digest)
            # Simulate a new owner epoch within this isolated session.
            conn.execute("UPDATE pg_temp.bob_paper_offload_proof SET owner_epoch=2")
            self.assertFalse(apply(conn, rev, epoch, exit_req, exit_result))
            self.assertTrue(apply(conn, rev, 2, exit_req, exit_result))
            final = read(conn)
            self.assertEqual(final[:3], (2, 2, exit_result["nextStateDigest"]))
            self.assertEqual(final[3]["completedPairs"], 1)
            self.assertIsNone(final[3]["active"])
            print("BOB_PAPER_OFFLOAD_PROOF duplicate=blocked stale_owner=blocked "
                  "rollback=verified exact_readback=verified")


    def test_durable_cross_session_handoff(self):
        """CI-only PostgreSQL: committed state, old-owner rejection and restart."""
        import psycopg
        from psycopg import sql
        from psycopg.conninfo import conninfo_to_dict

        dsn = os.environ["BOB_TEST_DATABASE_URL"]
        self.assertNotEqual(dsn, os.environ.get("DATABASE_URL"))
        info = conninfo_to_dict(dsn)
        # Only the existing disposable, loopback GitHub CI service is allowed.
        self.assertIn(info.get("host"), ("localhost", "127.0.0.1", "::1"))
        self.assertEqual(info.get("dbname"), "bob_auth_test")
        ns = "paper_offload_ci_" + uuid.uuid4().hex
        relation = sql.Identifier(ns, "bob_paper_offload_proof")
        now = clock("2026-11-30T08:00:00+01:00")
        state = study.seed(now - 1000)
        req = request(state, now)
        opened = pilot.evaluate(req)
        with psycopg.connect(dsn, autocommit=True) as admin:
            admin.execute(sql.SQL("CREATE SCHEMA {}").format(sql.Identifier(ns)))
            try:
                admin.execute(sql.SQL(
                    "CREATE TABLE {} (id text PRIMARY KEY, revision bigint NOT NULL "
                    "CHECK(revision >= 0), owner_epoch bigint NOT NULL CHECK(owner_epoch > 0), "
                    "digest text NOT NULL, canonical_state text NOT NULL)"
                ).format(relation))
                admin.execute(sql.SQL("INSERT INTO {} VALUES(%s,0,1,%s,%s)").format(relation),
                              (study.VERSION, pilot.digest(state), pilot.canonical(state).decode("ascii")))
                with psycopg.connect(dsn) as old, psycopg.connect(dsn) as new:
                    stale = read(new, ns)
                    new.commit()
                    self.assertTrue(apply(old, 0, 1, req, opened, ns))
                    old.commit()
                    # A lost acknowledgement must not permit another entry.
                    self.assertFalse(apply(new, stale[0], stale[1], req, opened, ns))
                    new.commit()
                    rev, epoch, digest, saved = read(new, ns)
                    self.assertEqual((rev, epoch, digest), (1, 1, opened["nextStateDigest"]))
                    self.assertEqual(saved, opened["state"])
                    exit_req = request(saved, now + 30000, 2604)
                    exited = pilot.evaluate(exit_req)
                    # Transfer the owner atomically against the exact checkpoint.
                    handoff = sql.SQL("UPDATE {} SET owner_epoch=owner_epoch+1 "
                                      "WHERE id=%s AND owner_epoch=%s AND revision=%s "
                                      "AND digest=%s RETURNING owner_epoch").format(relation)
                    self.assertEqual(new.execute(handoff, (study.VERSION, 1, rev, digest)).fetchone(), (2,))
                    new.commit()
                    self.assertIsNone(old.execute(handoff, (study.VERSION, 1, rev, digest)).fetchone())
                    self.assertFalse(apply(old, rev, 1, exit_req, exited, ns))
                    old.commit()
                    self.assertTrue(apply(new, rev, 2, exit_req, exited, ns))
                    # Simulate loss before commit; neither state nor revision advances.
                    new.rollback()
                    self.assertEqual(read(old, ns), (rev, 2, digest, saved))
                    old.commit()
                    self.assertTrue(apply(new, rev, 2, exit_req, exited, ns))
                    new.commit()
                # Fresh connection must recover the committed ledger exactly.
                with psycopg.connect(dsn) as restarted:
                    final = read(restarted, ns)
                    self.assertEqual(final, (2, 2, exited["nextStateDigest"], exited["state"]))
                    self.assertEqual(final[3]["completedPairs"], 1)
                    self.assertIsNone(final[3]["active"])
                    self.assertEqual(final[3]["startedAt"], state["startedAt"])
                    self.assertFalse(apply(restarted, rev, 2, exit_req, exited, ns))
                print("BOB_PAPER_CROSS_SESSION committed_restart=verified "
                      "lost_ack=blocked old_owner=blocked uncommitted_exit=rolled_back")
            finally:
                admin.execute(sql.SQL("DROP TABLE IF EXISTS {}").format(relation))
                admin.execute(sql.SQL("DROP SCHEMA {}").format(sql.Identifier(ns)))


if __name__ == "__main__":
    unittest.main()
