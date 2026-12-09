"""Exercise the actual archive SQL against an isolated temporary PostgreSQL table."""
import os
import unittest
from datetime import datetime, timezone
from unittest.mock import patch

import weekend_archive as w


@unittest.skipUnless(os.environ.get('BOB_TEST_DATABASE_URL'), 'Postgres integration')
class ArchiveRamTests(unittest.TestCase):
    def test_replay_returns_no_chart_and_submits_no_upsert(self):
        import psycopg

        class Trace:
            def __init__(self, conn):
                self.conn, self.sql, self.read = conn, [], []
            def execute(self, sql, args):
                self.sql.append(sql.strip().split()[0])
                self.cur = self.conn.execute(sql, args)
                return self
            def fetchone(self):
                row = self.cur.fetchone()
                self.read.append(row)
                return row

        with psycopg.connect(os.environ['BOB_TEST_DATABASE_URL']) as conn:
            conn.execute('CREATE TEMP TABLE bob_weekend_archive (data_key text primary key, '
                         'quote_at timestamptz not null, payload jsonb not null)')
            end = int(datetime.now(timezone.utc).timestamp()//60)*60000
            for key, instrument in [('chart:1m','XAU/USD'),('cfd-chart:1m','GOLD-CFD')]:
                def chart(t, price):
                    return dict(at=datetime.fromtimestamp(t/1000, timezone.utc).isoformat(),
                                bars=[dict(openTime=t-i*60000, open=price, high=price,
                                           low=price, close=price, instrument=instrument,
                                           isOpen=False) for i in (2,1)])
                def write(item):
                    t = Trace(conn)
                    r = w.handle(t, 'write', {'items':{key:item}})
                    self.assertEqual(r['accepted'], 1)
                    return r['skippedCharts'], t.sql, t.read

                first = chart(end-60000, 100.)
                self.assertEqual(write(first), (0, ['SELECT','INSERT'], [None]))
                for t in (end-60000,end-120000):
                    with patch.object(w.json, 'dumps', side_effect=AssertionError('serialized replay')):
                        self.assertEqual(write(chart(t, 999.)), (1, ['SELECT'], [(None,)]))
                self.assertEqual(write(chart(end, 103.)), (0, ['SELECT','INSERT'], [(first,)]))
                final = conn.execute('SELECT payload FROM bob_weekend_archive WHERE data_key=%s',(key,)).fetchone()[0]
                self.assertEqual([b['close'] for b in final['bars']], [100.,103.,103.])
                self.assertEqual(final['at'], chart(end,103.)['at'])
