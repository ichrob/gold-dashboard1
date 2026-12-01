"""Regression for bounded historical research report transport."""
import json
import os
import unittest
import uuid
from datetime import date, datetime, timezone, timedelta
from unittest.mock import Mock, patch

import strategy_lab_store as store


class ResearchProjectionTests(unittest.TestCase):
    def test_latest_report_and_history_contract(self):
        today = date(2026, 11, 28)
        at = datetime(2026, 11, 28, tzinfo=timezone.utc)
        latest = {"closedBars": 600, "version": "v1",
                  "replay": {"id": "example", "available": True},
                  "folds": [{"test": "complete"}]}
        conn = Mock()
        rows = [(today, at, 3, "evaluated", "v1", latest, 600),
                (today-timedelta(days=1), at, 2, "evaluated", "v0", None, 599),
                (today-timedelta(days=2), at, 1, "insufficient", "v0", None, None)]
        conn.execute.return_value.fetchall.return_value = rows
        conn.execute.return_value.fetchone.return_value = None
        with patch("gold_api_research_service.summary", return_value={"ok": True}):
            result = store.handle(conn, "read", {})
        self.assertEqual(result["latestReport"]["folds"], [{"test": "complete"}])
        self.assertFalse(result["latestReport"]["replay"]["available"])
        self.assertEqual([r["closedBars"] for r in result["automation"]["history"]],
                         [600, 599, None])
        self.assertEqual(result["automation"]["lastDay"], today.isoformat())
        self.assertEqual(result["goldDailyContext"], {"ok": True})
        self.assertEqual(conn.execute.call_args_list[0].args[0], store.REPORT_READ_SQL)

    def test_empty_history(self):
        conn = Mock()
        conn.execute.return_value.fetchall.return_value = []
        with patch("gold_api_research_service.summary", return_value={}):
            result = store.handle(conn, "read", {})
        self.assertIsNone(result["latestReport"])
        self.assertIsNone(result["automation"]["lastDay"])
        self.assertEqual(result["automation"]["history"], [])


@unittest.skipUnless(os.environ.get("BOB_TEST_DATABASE_URL"), "CI PostgreSQL integration")
class ResearchProjectionDatabaseTests(unittest.TestCase):
    def test_only_latest_full_json_returned_with_same_history_and_no_mutation(self):
        import psycopg
        from psycopg import sql
        schema = "report_projection_" + uuid.uuid4().hex
        with psycopg.connect(os.environ["BOB_TEST_DATABASE_URL"]) as conn:
            conn.execute(sql.SQL("CREATE SCHEMA {}").format(sql.Identifier(schema)))
            conn.commit()
            try:
                conn.execute(sql.SQL("SET search_path TO {}").format(sql.Identifier(schema)))
                store.init(conn)
                start = date(2026, 11, 1)
                for i in range(16):
                    report = {"closedBars": i, "largeHistory": "x" * 100000,
                              "version": "v1"}
                    conn.execute("""INSERT INTO bob_strategy_lab_daily
                        (run_day,calculated_at,last_bar_at,status,version,report)
                        VALUES (%s,now(),%s,'evaluated','v1',%s::jsonb)""",
                        (start+timedelta(days=i), i, json.dumps(report)))
                old = conn.execute("""SELECT run_day,calculated_at,last_bar_at,status,version,report
                    FROM bob_strategy_lab_daily ORDER BY run_day DESC LIMIT 14""").fetchall()
                projected = conn.execute(store.REPORT_READ_SQL).fetchall()
                self.assertEqual(len(projected), 14)
                self.assertEqual(projected[0][5], old[0][5])
                self.assertTrue(all(r[5] is None for r in projected[1:]))
                self.assertEqual([r[6] for r in projected], [r[5]["closedBars"] for r in old])
                # Measure serialized application-side result, not database RSS.
                old_bytes = sum(len(json.dumps(r[5]).encode()) for r in old)
                new_bytes = sum(len(json.dumps(r[5:]).encode()) for r in projected)
                self.assertLess(new_bytes, old_bytes / 10)
                with patch("gold_api_research_service.summary", return_value={}):
                    result = store.handle(conn, "read", {})
                self.assertEqual(result["latestReport"], old[0][5])
                self.assertEqual([r["closedBars"] for r in result["automation"]["history"]],
                                 [r[5]["closedBars"] for r in old])
                self.assertEqual(conn.execute("SELECT count(*) FROM bob_strategy_lab_daily").fetchone()[0], 16)
            finally:
                conn.rollback()
                conn.execute(sql.SQL("DROP SCHEMA {} CASCADE").format(sql.Identifier(schema)))
                conn.commit()


if __name__ == "__main__":
    unittest.main()
