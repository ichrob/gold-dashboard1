"""Isolated proof of row-level checkpoint writes; NOT wired into Bob's live path.

Only session-local PostgreSQL temp tables are used. The production evidence
archive, restore format, trade logic and current checkpoint remain unchanged.
"""
import copy
import json
import os
import unittest

import candle_reliability as candles

DDL = """
CREATE TEMP TABLE bob_proof_checkpoint_head(
  key text PRIMARY KEY, latest bigint NOT NULL, count integer NOT NULL
) ON COMMIT DROP;
CREATE TEMP TABLE bob_proof_checkpoint_rows(
  key text NOT NULL, open_time bigint NOT NULL, payload jsonb NOT NULL,
  PRIMARY KEY(key, open_time)
) ON COMMIT DROP;
"""

def apply_snapshot(conn, key, rows):
    """Preserve the legacy acceptance fence and exact canonical candle payload."""
    if not rows:
        raise ValueError("empty snapshot")
    latest = rows[-1]["openTime"]
    # The production migration would need durable metadata, a per-key lock,
    # evidence-first atomicity and mixed-version/restore compatibility.
    # This proof uses a single isolated session.
    current = conn.execute(
        "SELECT latest,count FROM pg_temp.bob_proof_checkpoint_head WHERE key=%s",
        (key,),
    ).fetchone()
    if current and (latest < current[0] or
                    (latest == current[0] and len(rows) < current[1])):
        return {"accepted": False, "changed": 0, "retired": 0}
    data = json.dumps(rows, allow_nan=False, separators=(",", ":"))
    changed = conn.execute("""
        INSERT INTO pg_temp.bob_proof_checkpoint_rows(key,open_time,payload)
        SELECT %s,(value->>'openTime')::bigint,value
        FROM jsonb_array_elements(%s::jsonb)
        ON CONFLICT(key,open_time) DO UPDATE SET payload=excluded.payload
        WHERE bob_proof_checkpoint_rows.payload IS DISTINCT FROM excluded.payload
        """, (key, data)).rowcount
    retired = conn.execute("""
        DELETE FROM pg_temp.bob_proof_checkpoint_rows
        WHERE key=%s AND NOT(open_time=ANY(%s::bigint[]))
        """, (key, [row["openTime"] for row in rows])).rowcount
    conn.execute("""
        INSERT INTO pg_temp.bob_proof_checkpoint_head(key,latest,count)
        VALUES(%s,%s,%s)
        ON CONFLICT(key) DO UPDATE SET latest=excluded.latest,count=excluded.count
        WHERE (bob_proof_checkpoint_head.latest,bob_proof_checkpoint_head.count)
              IS DISTINCT FROM (excluded.latest,excluded.count)
        """, (key, latest, len(rows)))
    return {"accepted": True, "changed": changed, "retired": retired}

def read_snapshot(conn,key):
    return [r[0] for r in conn.execute("""
        SELECT payload FROM pg_temp.bob_proof_checkpoint_rows
        WHERE key=%s ORDER BY open_time
        """,(key,)).fetchall()]

@unittest.skipUnless(os.environ.get("BOB_TEST_DATABASE_URL") and
                     os.environ.get("GITHUB_ACTIONS")=="true",
                     "isolated PostgreSQL CI only")
class RowCheckpointProof(unittest.TestCase):
    def test_rolling_window_and_corrections_preserve_exact_rows(self):
        import psycopg
        from test_ema200_history_backfill import candle_series
        dsn=os.environ["BOB_TEST_DATABASE_URL"]
        self.assertNotEqual(dsn,os.environ.get("DATABASE_URL"))
        rows=candle_series(1201,step=60000)
        for row in rows:
            row["source"]=candles.SOURCES["biquote"]
        key="biquote/1m"
        rows=candles.validated(key,rows)
        initial=rows[:-1]
        with psycopg.connect(dsn) as conn:
            conn.execute(DDL)
            self.assertEqual(apply_snapshot(conn,key,initial)["changed"],1200)
            self.assertEqual(read_snapshot(conn,key),initial)
            same=apply_snapshot(conn,key,copy.deepcopy(initial))
            self.assertEqual((same["changed"],same["retired"]),(0,0))
            advanced=rows[1:]
            delta=apply_snapshot(conn,key,advanced)
            self.assertEqual((delta["changed"],delta["retired"]),(1,1))
            self.assertEqual(read_snapshot(conn,key),advanced)
            correction=copy.deepcopy(advanced)
            correction[-1]["high"]+=1
            delta=apply_snapshot(conn,key,correction)
            self.assertEqual((delta["changed"],delta["retired"]),(1,0))
            self.assertEqual(read_snapshot(conn,key),correction)
            self.assertFalse(apply_snapshot(conn,key,initial)["accepted"])
            self.assertFalse(apply_snapshot(conn,key,correction[1:])["accepted"])
            self.assertEqual(read_snapshot(conn,key),correction)
            with self.assertRaises(RuntimeError):
                with conn.transaction():
                    apply_snapshot(conn,key,advanced)
                    raise RuntimeError("simulate transaction rollback")
            self.assertEqual(read_snapshot(conn,key),correction)
            # Logical row writes, not measured RAM, TOAST bytes or WAL reduction.
            print("BOB_CHECKPOINT_ROW_PROOF initial=1200 unchanged=0 append=1 retired=1 correction=1 rollback=verified")
