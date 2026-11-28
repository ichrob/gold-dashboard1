"""Quality report streaming: bounded fetches and exact original report parity."""
from contextlib import contextmanager
import os
import unittest
from unittest.mock import MagicMock, patch

import metric_quality as q

NOW = 1800000000000
CI_DSN = "postgresql://postgres:ci-test-only@localhost:5432/bob_auth_test"


class CursorTests(unittest.TestCase):
    def test_bounded_fetch_and_cursor_cleanup(self):
        conn = MagicMock()
        conn.autocommit = False
        cursor = conn.cursor.return_value.__enter__.return_value
        cursor.fetchmany.side_effect = [list(range(128)), [128], []]
        with q._report_rows(conn, NOW) as rows:
            self.assertEqual(list(rows), list(range(129)))
        self.assertTrue(conn.cursor.call_args.kwargs["name"].startswith("bob_metric_report_"))
        cursor.execute.assert_called_once_with(q._REPORT_SQL, (q.VERSION, NOW-30*86400000))
        self.assertEqual([c.args for c in cursor.fetchmany.call_args_list], [(128,)]*3)
        cursor.fetchall.assert_not_called()
        conn.transaction.assert_not_called()
        conn.cursor.return_value.__exit__.assert_called_once()

    def test_autocommit_transaction_and_exception_cleanup(self):
        conn = MagicMock()
        conn.autocommit = True
        cursor = conn.cursor.return_value.__enter__.return_value
        cursor.fetchmany.side_effect = [[1], RuntimeError("fixture")]
        with self.assertRaises(RuntimeError):
            with q._report_rows(conn, NOW) as rows:
                list(rows)
        conn.transaction.assert_called_once()
        conn.transaction.return_value.__exit__.assert_called_once()
        conn.cursor.return_value.__exit__.assert_called_once()


@unittest.skipUnless(
    os.getenv("GITHUB_ACTIONS") == "true"
    and os.getenv("BOB_TEST_DATABASE_URL") == CI_DSN,
    "isolated CI PostgreSQL only",
)
class PostgreSQLParityTests(unittest.TestCase):
    def test_full_report_and_limit_equal_to_original_query(self):
        import psycopg
        with psycopg.connect(CI_DSN, connect_timeout=3) as conn:
            conn.execute("""CREATE TEMP TABLE bob_metric_checks (
                version text NOT NULL, scope text NOT NULL, bar_at bigint NOT NULL,
                checked_at bigint NOT NULL, payload jsonb NOT NULL,
                PRIMARY KEY(version,scope,bar_at)) ON COMMIT DROP""")
            conn.execute("CREATE INDEX ON bob_metric_checks(checked_at)")
            conn.execute("""INSERT INTO bob_metric_checks
                SELECT %s, 'product:fixture', %s-i, %s-i,
                  jsonb_build_object('at',%s-i,'checkedAt',%s-i,
                    'metrics', jsonb_build_object('gearing',
                        jsonb_build_object('absoluteError',
                            CASE WHEN i%%3=0 THEN NULL ELSE (i%%13)::float/10 END,
                            'status',CASE WHEN i%%3=0 THEN 'unavailable'
                                WHEN i%%7=0 THEN 'mismatch' ELSE 'matched' END)))
                FROM generate_series(1,10001) AS i""",
                (q.VERSION, NOW,NOW,NOW,NOW))
            @contextmanager
            def original_reader(c, now):
                yield c.execute(q._REPORT_SQL, (q.VERSION,now-30*86400000)).fetchall()
            with patch.object(q, "_report_rows", original_reader):
                expected = q.report(conn, NOW)
            # Exercise another SQL statement during a server cursor's lifetime,
            # like the archive-pointer resolver's metadata lookup.
            import cold_metrics
            resolve = cold_metrics.resolve
            calls = []
            def resolver(c, row, scope, **kwargs):
                if not calls:
                    self.assertEqual(c.execute("SELECT 1").fetchone(), (1,))
                    calls.append(True)
                return resolve(c, row, scope, **kwargs)
            with patch.object(cold_metrics, "resolve", resolver):
                actual = q.report(conn, NOW)
            self.assertEqual(actual, expected)
            self.assertTrue(actual["truncated"])
            self.assertEqual(actual["rows"][0]["count"]+actual["rows"][0]["missing"],10000)
            self.assertEqual(calls,[True])
            self.assertEqual(conn.execute("SELECT count(*) FROM bob_metric_checks").fetchone()[0],10001)
