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


    def test_buffer_cache_summary_units_and_safe_schema(self):
        conn=MagicMock()
        conn.execute.return_value.fetchall.return_value=[('custom"schema',True,True)]
        conn.execute.return_value.fetchone.return_value=(100,20,5,3,8192)
        result=r.buffer_cache_once(conn)
        self.assertEqual(result['status'],'observed')
        self.assertEqual(result['usedBufferBytes'],819200)
        self.assertEqual(result['totalBufferBytes'],983040)
        self.assertEqual(result['buffersDirty'],5)
        sql=[x.args[0] for x in conn.execute.call_args_list]
        self.assertEqual(sql[0],'SET TRANSACTION READ ONLY')
        self.assertIn('"custom""schema".pg_buffercache_summary()',sql[-1])
        self.assertIn('not-resident-memory',result['scope'])

    def test_buffer_cache_no_query_without_unique_permission(self):
        for candidates in ([],[('public',False,True)],[('public',True,False)],
                           [('public',True,True),('other',True,True)]):
            conn=MagicMock()
            conn.execute.return_value.fetchall.return_value=candidates
            result=r.buffer_cache_once(conn)
            self.assertEqual(result['status'],'unavailable')
            self.assertNotIn('usedBufferBytes',result)
            self.assertEqual(conn.execute.call_count,5)
            conn.execute.return_value.fetchone.assert_not_called()

    def test_buffer_cache_errors_are_unknown_and_not_retried(self):
        conn=MagicMock()
        conn.execute.return_value.fetchall.return_value=[('public',True,True)]
        conn.execute.return_value.fetchone.side_effect=RuntimeError('private')
        result=r.buffer_cache_once(conn)
        self.assertEqual(result['reason'],'query-unavailable')
        self.assertNotIn('private',json.dumps(result))
        self.assertEqual(conn.execute.call_count,6)

    def test_buffer_only_run_no_regular_samples_or_retry(self):
        connection=MagicMock()
        records=[]
        sleeper=MagicMock()
        with patch.object(r,'sample') as sample, patch.object(
                r,'buffer_cache_once',return_value={'status':'unavailable'}) as probe:
            r.run(60,connect=connection,clock=lambda:0,sleep=sleeper,
                  output=records.append,buffer_cache_only=True)
        probe.assert_called_once()
        sample.assert_not_called()
        sleeper.assert_not_called()
        self.assertEqual(connection.call_count,1)
        self.assertEqual(records[-1]['samples'],1)

    def test_buffer_only_still_requires_deadline(self):
        with patch.dict(os.environ,{'BOB_RAM_BUFFERCACHE_ONCE':'1',
                                    'BOB_RAM_DETECTIVE_UNTIL':''}), patch.object(r.threading,'Thread') as t:
            self.assertFalse(r.start())
            t.assert_not_called()


    def test_memory_once_one_connection_and_no_loop(self):
        connection=MagicMock()
        conn=connection.return_value.__enter__.return_value
        records=[]
        sleeper=MagicMock()
        revision='a'*40
        with patch.dict(os.environ,{'RENDER_GIT_COMMIT':revision}), patch.object(
                r,'sample',return_value={'status':'observed','memoryDetails':{}}) as sample, patch.object(
                r,'buffer_cache_once',return_value={'status':'observed'}) as buffer:
            r.run(60,connect=connection,clock=lambda:0,sleep=sleeper,
                  output=records.append,memory_once=True,monotonic=lambda:1)
        connection.assert_called_once()
        sample.assert_called_once_with(conn,detail=True)
        buffer.assert_called_once_with(conn)
        sleeper.assert_not_called()
        self.assertEqual(len(records),2)
        self.assertEqual(records[0]['scope'],'one-shot-sql-memory-not-resident-memory')
        self.assertEqual(records[0]['revision'],revision)
        self.assertIn('startedAtUtc',records[0])
        self.assertIn('finishedAtUtc',records[0]['bufferCache'])
        self.assertEqual(records[-1]['samples'],1)

    def test_memory_once_deadline_expired_between_sections(self):
        connection=MagicMock()
        clock=[0]
        records=[]
        def activity(conn,detail):
            clock[0]=60
            return {'status':'observed'}
        with patch.object(r,'sample',side_effect=activity) as sample, patch.object(
                r,'buffer_cache_once') as buffer:
            r.run(60,connect=connection,clock=lambda:clock[0],
                  output=records.append,memory_once=True)
        sample.assert_called_once()
        buffer.assert_not_called()
        self.assertEqual(records[0]['bufferCache']['reason'],'deadline-expired')
        self.assertEqual(records[-1]['samples'],1)

    def test_memory_once_conflict_never_connects(self):
        connection=MagicMock()
        records=[]
        r.run(60,connect=connection,clock=lambda:0,output=records.append,
              memory_once=True,buffer_cache_only=True)
        connection.assert_not_called()
        self.assertEqual(records[-1]['samples'],0)

    def test_memory_once_start_fails_closed(self):
        now=dt.datetime(2026,12,2,tzinfo=dt.timezone.utc).timestamp()
        for memory,buffer,until in (
                ('1','0',''),('1','1','2026-12-02T00:15:00Z'),
                ('typo','0','2026-12-02T00:15:00Z')):
            with patch.dict(os.environ,{'BOB_RAM_MEMORY_ONCE':memory,
                                        'BOB_RAM_BUFFERCACHE_ONCE':buffer,
                                        'BOB_RAM_DETECTIVE_UNTIL':until}), patch.object(
                    r.time,'time',return_value=now), patch.object(r.threading,'Thread') as t:
                self.assertFalse(r.start())
                t.assert_not_called()

    def test_memory_once_error_no_retry_no_private_error(self):
        connection=MagicMock()
        records=[]
        with patch.object(r,'sample',side_effect=RuntimeError('private-secret')) as sample, patch.object(
                r,'buffer_cache_once') as buffer:
            r.run(60,connect=connection,clock=lambda:0,output=records.append,memory_once=True)
        connection.assert_called_once()
        sample.assert_called_once()
        buffer.assert_not_called()
        self.assertEqual(records[0]['status'],'unavailable')
        self.assertEqual(records[-1]['samples'],0)
        self.assertNotIn('private-secret',json.dumps(records))

    def test_memory_once_expired_after_connect(self):
        connection=MagicMock()
        records=[]
        with patch.object(r,'sample') as sample, patch.object(r,'buffer_cache_once') as buffer:
            clock=MagicMock(side_effect=[0,60])
            r.run(60,connect=connection,clock=clock,output=records.append,memory_once=True)
        sample.assert_not_called()
        buffer.assert_not_called()
        self.assertEqual(records[-1]['samples'],0)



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

    @unittest.skipUnless(os.environ.get('GITHUB_ACTIONS')=='true',
                         'Extension installation only in isolated GitHub CI')
    def test_real_buffer_cache_summary(self):
        import psycopg
        dsn=os.environ['BOB_TEST_DATABASE_URL']
        self.assertNotEqual(dsn,os.environ.get('DATABASE_URL'),
                            'Never install into the application database')
        with psycopg.connect(dsn,autocommit=True) as conn:
            if conn.info.server_version < 160000:
                self.skipTest('pg_buffercache_summary requires PostgreSQL 16+')
            existed=conn.execute(
                "SELECT EXISTS(SELECT 1 FROM pg_catalog.pg_extension "
                "WHERE extname='pg_buffercache')").fetchone()[0]
            if not existed:
                conn.execute('CREATE EXTENSION pg_buffercache')
            try:
                result=r.buffer_cache_once(conn)
                self.assertEqual(result['status'],'observed',result)
                self.assertGreater(result['totalBufferBytes'],0)
                self.assertEqual(result['totalBufferBytes'],
                    (result['buffersUsed']+result['buffersUnused'])*result['blockSizeBytes'])
                self.assertEqual(result['usedBufferBytes'],
                    result['buffersUsed']*result['blockSizeBytes'])
                self.assertEqual(conn.info.transaction_status,
                                 psycopg.pq.TransactionStatus.IDLE)
            finally:
                if not existed:
                    conn.execute('DROP EXTENSION pg_buffercache')
            print('BOB_PG_BUFFERCACHE_INTEGRATION_PROOF status=passed server_major='+str(conn.info.server_version//10000), flush=True)
