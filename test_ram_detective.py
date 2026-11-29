import datetime as dt
import json
import os
import unittest
from unittest.mock import MagicMock, patch

import ram_detective as r


class RamDetectiveTests(unittest.TestCase):
    def test_deadline_bounded_and_timezone_required(self):
        now=dt.datetime(2026,11,29,tzinfo=dt.timezone.utc).timestamp()
        self.assertEqual(r.deadline('2026-11-29T00:15:00Z',now),now+900)
        for value in ('', 'bad', '2026-11-29T00:15:00',
                      '2026-11-29T00:31:00Z','2026-11-28T23:00:00Z'):
            self.assertIsNone(r.deadline(value,now))

    def test_disabled_does_not_start_thread(self):
        with patch.dict(os.environ,{'BOB_RAM_DETECTIVE_UNTIL':''}), patch.object(r.threading,'Thread') as t:
            self.assertFalse(r.start())
            t.assert_not_called()

    def test_sample_redacted_and_read_only(self):
        conn=MagicMock()
        conn.execute.side_effect=[
            None,None,None,
            MagicMock(**{'fetchall.return_value':[('client backend','active','IO',2),
                ('secret-backend','secret-state','secret-wait',1)]}),
            MagicMock(**{'fetchone.return_value':(None,1,2,3,4,5,6,7,8,9)}),
            MagicMock(**{'fetchone.return_value':(1,)})]
        report=r.sample(conn)
        self.assertEqual(report['vacuumWorkers'],1)
        self.assertEqual(report['counters']['tempBytes'],2)
        self.assertEqual(report['groups'][1]['backend'],'other')
        self.assertNotIn('secret',json.dumps(report))
        self.assertEqual(conn.execute.call_args_list[0].args[0],'SET TRANSACTION READ ONLY')
        self.assertNotIn('query,',r.SQL.lower())

    def test_optional_memory_views_are_independent_and_redacted(self):
        conn=MagicMock()
        conn.execute.side_effect=[
            None,None,None,MagicMock(**{'fetchone.return_value':(False,)}),
            None,None,None,MagicMock(**{'fetchone.return_value':(True,)}),
            MagicMock(**{'fetchone.return_value':(1000,900)})]
        result=r.memory_details(conn)
        self.assertEqual(result['observerContexts'],{'status':'unavailable'})
        self.assertEqual(result['sharedAllocations']['allocatedBytes'],1000)
        self.assertNotIn('private',json.dumps(result))
        executed=[call.args[0] for call in conn.execute.call_args_list]
        self.assertNotIn(r.MEMORY_QUERIES[0][2],executed)
        self.assertIn(r.MEMORY_QUERIES[1][2],executed)

    def test_memory_views_never_claim_resident_memory(self):
        conn=MagicMock()
        conn.execute.return_value.fetchone.side_effect=[
            (True,),(300,200,100),(True,),(500,400)]
        result=r.memory_details(conn)
        self.assertEqual(result['observerContexts']['usedBytes'],200)
        self.assertEqual(result['sharedAllocations']['requestedBytes'],400)
        self.assertNotIn('rss',json.dumps(result).lower())

    def test_expired_run_never_connects(self):
        connect=MagicMock()
        output=MagicMock()
        r.run(100,connect=connect,clock=lambda:101,output=output)
        connect.assert_not_called()
        self.assertEqual(output.call_args.args[0]['samples'],0)

    def test_failed_connection_no_retry_or_private_error(self):
        connect=MagicMock(side_effect=RuntimeError('secret-password'))
        records=[]
        r.run(100,connect=connect,clock=lambda:0,output=records.append)
        self.assertEqual(connect.call_count,1)
        self.assertEqual(records[0]['status'],'unavailable')
        self.assertNotIn('secret-password',json.dumps(records))

    def test_one_connection_and_bounded_samples(self):
        clock=[0]
        connection=MagicMock()
        records=[]
        with patch.object(r,'sample',return_value={'status':'observed'}):
            r.run(31,connect=connection,clock=lambda:clock[0],
                  sleep=lambda n:clock.__setitem__(0,clock[0]+n),output=records.append)
        self.assertEqual(connection.call_count,1)
        self.assertEqual(records[-1]['samples'],3)


@unittest.skipUnless(os.environ.get('BOB_TEST_DATABASE_URL'),'PostgreSQL integration')
class LiveProbeTests(unittest.TestCase):
    def test_real_catalogs(self):
        import psycopg
        with psycopg.connect(os.environ['BOB_TEST_DATABASE_URL'],autocommit=True) as conn:
            result=r.sample(conn,detail=True)
            self.assertIn(result['memoryDetails']['observerContexts']['status'], ('observed','unavailable'))
            self.assertEqual(result['status'],'observed')
            self.assertGreaterEqual(result['vacuumWorkers'],0)
            self.assertGreaterEqual(result['counters']['tempBytes'],0)
            self.assertEqual(conn.info.transaction_status,psycopg.pq.TransactionStatus.IDLE)
