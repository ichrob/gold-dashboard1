import copy
import os
import unittest
import uuid
from datetime import date, datetime, timezone, timedelta
from unittest.mock import Mock

import cumulative_intraday_report as adapter
import cumulative_report_store as store


def source(day=1):
    return (date(2026,11,day), "test-v1",
            datetime(2026,11,day,20,tzinfo=timezone.utc), "a"*64,
            "descriptive_only",
            {"version":"test-v1","status":"descriptive_only",
             "observations":{"values":[1,2,3],"text":"Grüße 🧪"*1600},
             "today":{"count":day}, "nullable":None, "enabled":False})


class AdapterTests(unittest.TestCase):
    def test_exact_full_record_roundtrip(self):
        row = source()
        digest, entries = adapter.pack(row)
        self.assertEqual(adapter.unpack(digest, entries), row)
        self.assertEqual(adapter.pack(adapter.unpack(digest, entries)),(digest,entries))
        self.assertGreater(len(entries),6)

    def test_unchanged_sections_shared_across_days(self):
        first, second = source(1), source(2)
        d1,e1 = adapter.pack(first)
        d2,e2 = adapter.pack(second)
        self.assertNotEqual(d1,d2)
        first_keys, second_keys = set(store._entries(e1)),set(store._entries(e2))
        self.assertEqual(len(second_keys-first_keys),2)
        self.assertGreater(len(first_keys & second_keys),4)

    def test_missing_tampered_or_extra_entry_rejected(self):
        digest, entries = adapter.pack(source())
        for changed in (entries[1:], copy.deepcopy(entries), entries+[{"sourceId":"other","record":{"x":1}}]):
            if len(changed)==len(entries):
                changed[0]["record"]["data"]="dGFtcGVy"
            with self.assertRaises(ValueError):
                adapter.unpack(digest,changed)

    def test_source_parity_uses_exact_read_and_no_writes(self):
        conn = Mock()
        conn.execute.return_value.fetchone.return_value = source()
        result = adapter.verify_source(conn, date(2026,11,1), "test-v1")
        self.assertEqual(result["status"],"roundtrip-confirmed")
        conn.execute.assert_called_once()
        self.assertTrue(conn.execute.call_args.args[0].startswith("SELECT "))
        self.assertEqual(conn.execute.call_args.args[1],(date(2026,11,1),"test-v1"))

    def test_oversized_source_rejected_not_truncated(self):
        row=list(source())
        row[-1]={"version":"test-v1","status":"descriptive_only","large":"x"*65536}
        with self.assertRaises(ValueError):
            adapter.pack(row)


@unittest.skipUnless(os.environ.get("BOB_TEST_DATABASE_URL"), "CI PostgreSQL integration")
class StoredAdapterTests(unittest.TestCase):
    def test_source_row_parity_and_shared_sections_across_generations(self):
        import psycopg
        from psycopg import sql
        from psycopg.types.json import Jsonb
        schema="cumulative_adapter_"+uuid.uuid4().hex
        with psycopg.connect(os.environ["BOB_TEST_DATABASE_URL"],autocommit=True) as conn:
            conn.execute(sql.SQL("CREATE SCHEMA {}").format(sql.Identifier(schema)))
            try:
                conn.execute(sql.SQL("SET search_path TO {}").format(sql.Identifier(schema)))
                import gold_research_daily
                gold_research_daily.init(conn)
                store.init(conn)
                all_keys=set()
                manifests=[]
                for day in (1,2,3):
                    row=source(day)
                    conn.execute("""INSERT INTO bob_intraday_research_daily
                        (run_day,version,calculated_at,input_sha,status,report)
                        VALUES(%s,%s,%s,%s,%s,%s)""",row[:-1]+(Jsonb(row[-1]),))
                    actual=adapter.read_source(conn,row[0],row[1])
                    digest,entries=adapter.pack(actual)
                    manifests.append(digest)
                    all_keys.update(store._entries(entries))
                    ack=store.append_snapshot(conn,"research",entries)
                    self.assertEqual(ack["entryCount"],len(all_keys))
                    self.assertEqual(adapter.read_stored(conn,ack["generation"],digest),row)
                self.assertLess(len(all_keys),sum(len(adapter.pack(source(i))[1]) for i in (1,2,3)))
                self.assertEqual(adapter.read_stored(conn,3,manifests[0]),source(1))
                self.assertEqual(adapter.read_stored(conn,3,manifests[1]),source(2))
                self.assertEqual(conn.execute("SELECT count(*) FROM bob_intraday_research_daily").fetchone()[0],3)
                conn.execute("""UPDATE bob_cumulative_report_snapshot_v1
                    SET created_at=clock_timestamp()-interval '26 hours',
                        superseded_at=clock_timestamp()-interval '25 hours'
                    WHERE generation=1""")
                self.assertEqual(store.prune_snapshots(conn,"research",enabled=True)["removed"],1)
                self.assertIsNone(adapter.read_stored(conn,1,manifests[0]))
                self.assertEqual(adapter.read_stored(conn,3,manifests[0]),source(1))
                self.assertEqual(adapter.read_stored(conn,2,manifests[1]),source(2))
            finally:
                conn.execute(sql.SQL("DROP SCHEMA {} CASCADE").format(sql.Identifier(schema)))
