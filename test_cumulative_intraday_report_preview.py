import os
import unittest
import uuid
from datetime import date
from unittest.mock import MagicMock, patch

import cumulative_intraday_report_preview as preview
from test_cumulative_intraday_report import source


class PreviewTests(unittest.TestCase):
    def test_measurements_and_no_raw_output(self):
        conn=MagicMock()
        conn.autocommit=True
        conn.info.transaction_status=0
        rows=[source(2),source(1)]
        conn.execute.return_value.fetchall.return_value=[(r[0],r[1],123) for r in rows]
        with patch.object(preview.adapter,"read_source",side_effect=rows) as read:
            result=preview.preview(conn)
        self.assertEqual(result["status"],"sampled")
        self.assertEqual(result["sourceRows"],2)
        self.assertEqual(result["sourcePostgresColumnBytes"],246)
        self.assertGreater(result["duplicateEntryReferences"],0)
        self.assertLess(result["normalizedSharedEntryBytes"],result["normalizedWithoutSharingBytes"])
        self.assertFalse(result["deletionAuthorized"])
        self.assertIsNone(result["physicalBytesFreed"])
        self.assertNotIn("Grüße",str(result))
        self.assertEqual(read.call_count,2)
        self.assertTrue(all(c.args[0].startswith(("SELECT ","SET ")) for c in conn.execute.call_args_list))

    def test_failure_does_not_publish_partial_sample(self):
        conn=MagicMock()
        conn.autocommit=True
        conn.info.transaction_status=0
        conn.execute.return_value.fetchall.return_value=[(date(2026,11,2),"test-v1",123)]
        with patch.object(preview.adapter,"read_source",return_value=None):
            self.assertEqual(preview.preview(conn),{"status":"unavailable","readOnly":True,
                "physicalBytesFreed":None,"deletionAuthorized":False})

    def test_invalid_bounds_before_database_access(self):
        conn=MagicMock()
        for value in (0,8,True):
            with self.assertRaises(ValueError):
                preview.preview(conn,limit=value)
        conn.execute.assert_not_called()


@unittest.skipUnless(os.environ.get("BOB_TEST_DATABASE_URL"), "CI PostgreSQL integration")
class PreviewDatabaseTests(unittest.TestCase):
    def test_real_postgres_readonly_sample_preserves_source(self):
        import psycopg
        from psycopg import sql
        from psycopg.types.json import Jsonb
        import gold_research_daily
        schema="cumulative_preview_"+uuid.uuid4().hex
        with psycopg.connect(os.environ["BOB_TEST_DATABASE_URL"],autocommit=True) as conn:
            conn.execute(sql.SQL("CREATE SCHEMA {}").format(sql.Identifier(schema)))
            try:
                conn.execute(sql.SQL("SET search_path TO {}").format(sql.Identifier(schema)))
                gold_research_daily.init(conn)
                for i in range(1,9):
                    row=source(i)
                    conn.execute("""INSERT INTO bob_intraday_research_daily
                        (run_day,version,calculated_at,input_sha,status,report)
                        VALUES(%s,%s,%s,%s,%s,%s)""",row[:-1]+(Jsonb(row[-1]),))
                original=conn.execute("SELECT * FROM bob_intraday_research_daily ORDER BY run_day").fetchall()
                measured=preview.preview(conn)
                self.assertEqual(measured["status"],"sampled")
                self.assertEqual(measured["sourceRows"],7)
                self.assertEqual(measured["firstDay"],"2026-11-02")
                self.assertEqual(measured["lastDay"],"2026-11-08")
                self.assertGreater(measured["sourcePostgresColumnBytes"],0)
                self.assertGreater(measured["duplicateEntryReferences"],0)
                self.assertEqual(conn.execute("SELECT * FROM bob_intraday_research_daily ORDER BY run_day").fetchall(),original)
                self.assertIsNone(conn.execute("SELECT to_regclass('bob_cumulative_report_entry_v1')").fetchone()[0])
            finally:
                conn.execute(sql.SQL("DROP SCHEMA {} CASCADE").format(sql.Identifier(schema)))
