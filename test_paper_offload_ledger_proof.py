"""PostgreSQL transport/ledger proof using synthetic checkpoints only.

Not a production migration. Session-local temporary table; no connection
factory, no persistent schema, no remote provider or live account writes.
The durable cross-host ownership handoff remains a separate requirement.
"""
import copy
import os
import unittest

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


def read(conn):
    row = conn.execute(
        "SELECT revision,owner_epoch,digest,canonical_state "
        "FROM pg_temp.bob_paper_offload_proof WHERE id=%s", (study.VERSION,)
    ).fetchone()
    if row is None:
        raise ValueError("missing-checkpoint")
    revision, epoch, digest, raw = row
    state = pilot.decode(raw.encode("ascii"))
    if pilot.digest(state) != digest:
        raise ValueError("corrupt-checkpoint")
    return revision, epoch, digest, state


def apply(conn, revision, epoch, req, response):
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
        "UPDATE pg_temp.bob_paper_offload_proof "
        "SET revision=revision+1,digest=%s,canonical_state=%s "
        "WHERE id=%s AND revision=%s AND owner_epoch=%s AND digest=%s "
        "RETURNING revision",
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


if __name__ == "__main__":
    unittest.main()
