import os
import unittest

import paper_checkpoint as checkpoint


@unittest.skipUnless(os.environ.get("BOB_TEST_DATABASE_URL"), "requires CI PostgreSQL")
class CompactCheckpointTests(unittest.TestCase):
    def test_heartbeat_restore_and_transition(self):
        import psycopg
        with psycopg.connect(os.environ["BOB_TEST_DATABASE_URL"]) as conn:
            for table in (checkpoint.SHADOW, checkpoint.INTRADAY):
                conn.execute(f"CREATE TEMP TABLE {table} (id text PRIMARY KEY, payload jsonb NOT NULL)")
                version = "ci"
                def read():
                    return checkpoint.locked_checkpoint(conn, table, version)
                def base_row():
                    return conn.execute(f"SELECT ctid::text,payload FROM {table} WHERE id=%s",
                                        (version,)).fetchone()
                original = dict(startedAt=1, checkedAt=2, open=[{"id": 1}])
                checkpoint.store(conn, table, version, read(), original)
                base = base_row()
                for at in (3, 4):
                    newer = dict(original, checkedAt=at)
                    checkpoint.store(conn, table, version, read(), newer)
                    self.assertEqual(read(), newer)
                    self.assertEqual(base_row(), base)
                changed = dict(newer, open=[], closed=[{"id": 1}])
                checkpoint.store(conn, table, version, read(), changed)
                self.assertEqual(read(), changed)
                self.assertNotEqual(base_row()[0], base[0])
                self.assertEqual(conn.execute(f"SELECT count(*) FROM {table}").fetchone()[0], 1)
