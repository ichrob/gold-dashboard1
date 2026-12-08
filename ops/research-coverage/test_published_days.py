import json
import sqlite3
import unittest
from pathlib import Path


class PublishedDays(unittest.TestCase):
    def test_closed_days_corrections_and_replay(self):
        db = sqlite3.connect(':memory:')
        db.executescript("""
            CREATE TABLE bob_research_coverage_daily_v1(campaign,day,reported_at,observed,valid,expected,
                PRIMARY KEY(campaign,day));
            CREATE TABLE bob_weekly_result_v1(id INTEGER PRIMARY KEY,at,payload);
            CREATE TABLE bob_weekly_inputs_v1(kind,slot,day,valid,PRIMARY KEY(kind,slot));
        """)
        migration = Path(__file__).with_name('published-days.sql').read_text()
        base = dict(day='2026-12-08', observed=1679, valid=1678, expected=1680, closed=True)

        def publish(at, rows):
            db.execute("""INSERT INTO bob_weekly_result_v1 VALUES(1,?,?)
                ON CONFLICT(id) DO UPDATE SET at=excluded.at,payload=excluded.payload""",
                       (at, json.dumps(dict(at=at, rows=rows))))

        def results():
            return db.execute('SELECT day,reported_at,valid FROM bob_research_coverage_daily_v1').fetchall()

        publish(10, [base, dict(base, day='2026-12-09', closed=False)])
        db.executescript(migration)
        self.assertEqual(results(), [('2026-12-08', 10, 1678)])
        db.executescript(migration)
        publish(11, [base])
        self.assertEqual(results(), [('2026-12-08', 10, 1678)])
        publish(12, [dict(base, valid=1679)])
        publish(9, [base])
        self.assertEqual(results(), [('2026-12-08', 12, 1679)])
        db.execute('DELETE FROM bob_weekly_result_v1')
        publish(13, [dict(base, day='2026-12-09'), dict(base, day='2026-12-10', valid=2000)])
        self.assertEqual(len(results()), 2)


if __name__ == '__main__':
    unittest.main()
