"""Pure and isolated PostgreSQL tests; never run against production."""
import os
import unittest
import uuid

import cumulative_report_store as store


def entry(identity, value):
    return {"sourceId": identity, "record": {"value": value}}


class EntryTests(unittest.TestCase):
    def test_exact_duplicates_and_distinct_revisions(self):
        self.assertEqual(len(store._entries([entry("a", 1), entry("a", 1)])), 1)
        self.assertEqual(len(store._entries([entry("a", 1), entry("b", 1)])), 2)
        self.assertEqual(len(store._entries([entry("a", 1), entry("a", 2)])), 2)

    def test_bounds_and_invalid_values(self):
        for batch in ([], [entry("a", float("nan"))], [entry("a", "x"*17000)],
                      [entry(str(i), i) for i in range(65)],
                      [{"sourceId": "", "record": {}}],
                      [entry(str(i), "x"*16000) for i in range(20)]):
            with self.subTest(length=len(batch)), self.assertRaises(ValueError):
                store._entries(batch)


@unittest.skipUnless(os.environ.get("BOB_TEST_DATABASE_URL"), "CI PostgreSQL integration")
class CumulativeDatabaseTests(unittest.TestCase):
    def setUp(self):
        import psycopg
        from psycopg import sql
        self.sql = sql
        self.conn = psycopg.connect(os.environ["BOB_TEST_DATABASE_URL"], autocommit=True)
        self.schema = "cumulative_" + uuid.uuid4().hex
        self.addCleanup(self.conn.close)
        self.conn.execute(sql.SQL("CREATE SCHEMA {}").format(sql.Identifier(self.schema)))
        self.addCleanup(self.conn.execute, sql.SQL("DROP SCHEMA {} CASCADE").format(sql.Identifier(self.schema)))
        self.conn.execute(sql.SQL("SET search_path TO {}").format(sql.Identifier(self.schema)))
        store.init(self.conn)

    def append(self, *items):
        return store.append_snapshot(self.conn, "research", list(items))

    def test_normalized_publication_and_paged_reader(self):
        self.assertEqual(self.append(entry("a", 1))["generation"], 1)
        self.assertEqual(self.append(entry("a", 1))["status"], "unchanged")
        self.assertEqual(self.append(entry("b", 2), entry("a", 1))["entryCount"], 2)
        self.assertEqual(self.append(entry("a", 3))["entryCount"], 3)
        first = store.read_page(self.conn, "research", 3, limit=2)
        second = store.read_page(self.conn, "research", 3, after=first["nextAfter"], limit=2)
        self.assertEqual(first["entryCount"], 3)
        self.assertIsNone(second["nextAfter"])
        self.assertCountEqual(first["entries"]+second["entries"],
                              [entry("a",1),entry("b",2),entry("a",3)])
        self.assertCountEqual(store.read_page(self.conn,"research",2)["entries"],
                              [entry("a",1),entry("b",2)])
        self.assertEqual(self.conn.execute(
            "SELECT count(*) FROM bob_cumulative_report_entry_v1").fetchone()[0], 3)
        self.assertEqual(store.append_snapshot(self.conn,"studies",[entry("a",1)])["entryCount"],1)
        self.assertEqual(store.read_page(self.conn,"studies",1)["entries"],[entry("a",1)])

    def test_retention_keeps_latest_two_and_waits_24_hours(self):
        for i in range(5):
            self.append(entry(str(i),i))
        self.assertEqual(store.prune_snapshots(self.conn,"research")["removed"],0)
        self.assertEqual(store.prune_snapshots(self.conn,"research",enabled=True)["removed"],0)
        self.conn.execute("""UPDATE bob_cumulative_report_snapshot_v1
            SET created_at=clock_timestamp()-interval '26 hours',
                superseded_at=clock_timestamp()-interval '25 hours'
            WHERE family='research' AND generation<5""")
        self.assertEqual(store.prune_snapshots(self.conn,"research",enabled=True,limit=2)["removed"],2)
        self.assertEqual(store.prune_snapshots(self.conn,"research",enabled=True)["removed"],1)
        self.assertEqual(store.prune_snapshots(self.conn,"research",enabled=True)["removed"],0)
        self.assertEqual(store.read_page(self.conn,"research",1)["status"],"missing")
        self.assertEqual(store.read_page(self.conn,"research",4)["entryCount"],4)
        self.assertEqual(store.read_page(self.conn,"research",5)["entryCount"],5)
        self.assertEqual(self.conn.execute(
            "SELECT count(*) FROM bob_cumulative_report_entry_v1").fetchone()[0],5)
        self.assertEqual(self.conn.execute(
            "SELECT array_agg(generation ORDER BY generation) FROM bob_cumulative_report_snapshot_v1").fetchone()[0],[4,5])

    def test_missing_coverage_refuses_prune(self):
        for i in range(3):
            self.append(entry(str(i),i))
        self.conn.execute("""UPDATE bob_cumulative_report_snapshot_v1
            SET created_at=clock_timestamp()-interval '26 hours',
                superseded_at=clock_timestamp()-interval '25 hours'
            WHERE generation=1""")
        self.conn.execute("DELETE FROM bob_cumulative_report_entry_v1 WHERE first_generation=1")
        self.assertEqual(store.prune_snapshots(self.conn,"research",enabled=True),
                         {"status":"coverage-unconfirmed","removed":0})
        self.assertEqual(self.conn.execute(
            "SELECT count(*) FROM bob_cumulative_report_snapshot_v1").fetchone()[0],3)

    def test_individual_old_marker_mismatch_blocks_direct_removal(self):
        for i in range(5):
            self.append(entry(str(i),i))
        self.conn.execute("""UPDATE bob_cumulative_report_snapshot_v1
            SET created_at=clock_timestamp()-interval '26 hours',
                superseded_at=clock_timestamp()-interval '25 hours'
            WHERE generation<5""")
        # Latest and previous marker counts still match; the older one does not.
        self.conn.execute("""UPDATE bob_cumulative_report_snapshot_v1
            SET entry_count=2 WHERE family='research' AND generation=1""")
        self.assertEqual(store.prune_snapshots(self.conn,"research",enabled=True),
                         {"status":"coverage-unconfirmed","removed":0})
        self.assertEqual(self.conn.execute(
            "SELECT count(*) FROM bob_cumulative_report_snapshot_v1").fetchone()[0],5)



if __name__ == "__main__":
    unittest.main()
