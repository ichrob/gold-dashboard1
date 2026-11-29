import os
import unittest
import uuid
from unittest.mock import Mock, patch
import weekly_review_sync as weekly


class ClosureTests(unittest.TestCase):
    def test_database_is_first_opened_after_market_reopens(self):
        db = Mock(side_effect=RuntimeError('database reached'))
        with patch('closed_market_policy.closed_seconds', side_effect=[7200, 0]) as schedule:
            self.assertEqual(weekly.sync(db), 7200)
            db.assert_not_called()
            with self.assertRaisesRegex(RuntimeError, 'database reached'):
                weekly.sync(db)
        db.assert_called_once_with()
        self.assertEqual([entry.args for entry in schedule.call_args_list], [('gold',), ('gold',)])


class SchemaApprovalTests(unittest.TestCase):
    def test_start_does_not_open_database_or_start_worker_without_approval(self):
        db = Mock()
        with patch.dict(os.environ, {weekly.TOKEN: 'test'}, clear=True), \
                patch.object(weekly.threading, 'Thread') as thread:
            weekly.start(db)
        db.assert_not_called()
        thread.assert_not_called()


class Fallback(unittest.TestCase):
    def test_outage_uses_dated_last_confirmed_result(self):
        conn=Mock()
        saved={'at':123,'rows':[]}
        conn.execute.return_value.fetchone.side_effect=[('state',),(True,saved)]
        with patch.dict(os.environ,{weekly.TOKEN:'test'}), patch.object(weekly,'call',side_effect=OSError):
            self.assertEqual(weekly.read(conn),(saved,'last-confirmed'))


@unittest.skipUnless(os.getenv('BOB_TEST_DATABASE_URL'),'PostgreSQL integration')
class WeeklyChanges(unittest.TestCase):
    def test_queue_is_transactional_and_captures_corrections_and_deletes(self):
        import psycopg
        from psycopg import sql
        with psycopg.connect(os.environ['BOB_TEST_DATABASE_URL']) as conn:
            schema='wk_'+uuid.uuid4().hex
            conn.execute(sql.SQL('CREATE SCHEMA {}').format(sql.Identifier(schema)))
            conn.execute(sql.SQL('SET LOCAL search_path TO {}').format(sql.Identifier(schema)))
            conn.execute('CREATE TABLE bob_improvement_observations(campaign text,slot bigint,day text,valid boolean,payload jsonb,PRIMARY KEY(campaign,slot))')
            conn.execute('CREATE TABLE bob_improvement_trials(campaign text,slot bigint,day text,phase text,payload jsonb,outcome jsonb,PRIMARY KEY(campaign,slot))')
            conn.execute("""INSERT INTO bob_improvement_observations VALUES(%s,1,'2026-11-27',true,'{"priceAt":2}')""",(weekly.CAMPAIGN,))
            weekly.bootstrap(conn,0)
            row=weekly.batch(conn)[0]
            self.assertEqual(row[3:6],['2026-11-27',1,2])
            conn.execute("""UPDATE bob_improvement_observations SET payload=payload||'{"extra":1}'::jsonb""")
            self.assertEqual(weekly.batch(conn)[0],row)
            with conn.transaction(force_rollback=True):
                conn.execute("DELETE FROM bob_improvement_observations")
                self.assertIsNone(weekly.batch(conn)[0][3])
            self.assertEqual(weekly.batch(conn)[0],row)
            conn.execute("""UPDATE bob_improvement_observations SET payload='{"priceAt":4}'""")
            correction=weekly.batch(conn)[0]
            self.assertGreater(correction[2],row[2])
            self.assertEqual(correction[5],4)
            conn.execute("""INSERT INTO bob_improvement_trials VALUES(%s,2,'2026-11-27','development',
                '{"valid":true,"ready":true,"adx":25,"at":1}',NULL)""",(weekly.CAMPAIGN,))
            conn.execute("""UPDATE bob_improvement_trials SET outcome='{"scenarios":[{"baseline":-1}]}'""")
            self.assertEqual(weekly.batch(conn)[1][-4:],[1,1,1,-1])
            conn.execute('TRUNCATE bob_improvement_observations')
            self.assertIsNone(weekly.batch(conn)[0][3])
            conn.rollback()
