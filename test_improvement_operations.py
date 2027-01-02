import unittest,os,json
from datetime import datetime,timezone,timedelta
from unittest.mock import Mock,MagicMock,patch
import improvement_operations as o
import improvement_tracker as m
from test_improvement_tracker import at

class OperationsTests(unittest.TestCase):
    def trade(self):
        return dict(tradeId='private-test',active=False,product=dict(currency='CHF',entry=10,quantity=2),
            purchase=dict(at='2026-10-19T08:00:00+02:00'),exitReceipt=dict(executedAt='2026-10-19T09:00:00+02:00'),
            actualExecution=dict(entryCHF=10,exitCHF=12,quantity=2,feesCHF=1,netCHF=3))
    def test_real_native_chf_and_missing_fees_remain_distinct(self):
        row=self.trade();r=o.cost_review([row],m.START)
        self.assertEqual(r['complete'],1);self.assertEqual(r['items'][0]['netCHF'],3)
        del row['actualExecution']['feesCHF']
        r=o.cost_review([row],m.START)
        self.assertEqual(r['complete'],0);self.assertIsNone(r['items'][0]['feesNative'])
        self.assertIn('Tatsächliche Kauf- und Verkaufsgebühren',r['items'][0]['missing'])
    def test_unknown_timezone_and_nan_never_complete(self):
        row=self.trade();row['purchase']={'executedLocal':'19.10.2026 08:00:00'}
        row['actualExecution']['entryCHF']=float('nan')
        r=o.cost_review([row],m.START)
        self.assertEqual(r['complete'],0);self.assertIsNone(r['items'][0]['entry'])
    def test_duplicate_reports_and_recurrence(self):
        t=datetime.now(timezone.utc)
        events=[(t,'detected','a'),(t,'detected','a'),(t+timedelta(seconds=10),'repair-verified','a'),
                (t+timedelta(seconds=10),'recovered','a'),(t+timedelta(seconds=20),'detected','a')]
        r=o.repair_episodes(events)
        self.assertEqual((r['episodes'],r['verified'],r['open'],r['recurrences']),(2,1,1,1))
        self.assertEqual(r['repeatedDetections'],1);self.assertEqual(r['meanRepairSeconds'],10)
        self.assertEqual(r['verifiedPct'],50)
        self.assertIsNone(o.repair_episodes([])['verifiedPct'])
    def test_ordinary_recovery_not_verified_repair(self):
        t=datetime.now(timezone.utc)
        r=o.repair_episodes([(t,'recovered','a'),(t,'detected','a')])
        self.assertEqual(r['verified'],0);self.assertEqual(r['recoveredWithoutVerifiedRepair'],1)
    def test_daily_outages_use_scheduled_denominator(self):
        conn=MagicMock();conn.execute.return_value.fetchall.return_value=[('2026-10-19',7,5,at(19,8,4),'stamp',at(19,8,4))]
        r=o.daily(conn,m.VERSION,at(19,8,5),m.START,[])[0]
        self.assertEqual((r['expected'],r['missingSlots'],r['invalidSlots']),(10,3,2))
        self.assertEqual(r['coveragePct'],50)
    def test_gate_never_approves_and_missing_phase_blocks(self):
        report=dict(assessment=dict(code='benefit',netDifferenceCHF=10,regimes=[dict(key=k,cases=30,days=5,difference=.1,stressDifference=.1) for k in ('rising','falling','sideways')]),
            real=dict(pairedCount=20,pairedDays=10),reliability=dict(coveragePct=100),progress=[100]*4,
            comparison=dict(cohort='baseline'),protocol=dict(candidate='test'))
        costs=dict(complete=20,missing=0)
        r=o.release_dossier(report,costs)
        self.assertTrue(r['evidenceReady']);self.assertFalse(r['approved']);self.assertFalse(r['automaticRuleChange'])
        report['assessment']['regimes'][0]['stressDifference']=-.1
        self.assertFalse(o.release_dossier(report,costs)['evidenceReady'])
        report['assessment']['regimes'][0]['stressDifference']=.1
        self.assertFalse(o.release_dossier(report,dict(complete=20,missing=1))['evidenceReady'])
    def test_telemetry_contains_no_private_trade_results(self):
        conn=Mock();row=dict(day='2026-10-19',observed=1,valid=1,expected=1,lastSlot=at(),lastValidSourceAt=at(),coveragePct=100)
        result=o.archive(conn,dict(protocol=dict(version='test'),dailyReview=[row],releaseDossier={'status':'blocked'}),at())
        self.assertEqual(set(result),{'version','at','persisted','day','observed','valid','expected','lastSlot','lastValidSourceAt','coveragePct'})

@unittest.skipUnless(os.getenv('BOB_TEST_DATABASE_URL'),'PostgreSQL integration')
class OperationsDatabaseTests(unittest.TestCase):
    def test_daily_clock_cache_matches_original_and_skips_payload_rescan(self):
        import psycopg
        with psycopg.connect(os.environ['BOB_TEST_DATABASE_URL']) as conn, patch.object(o,'_daily_prices',{}):
            conn.execute("""CREATE TEMP TABLE bob_improvement_observations
                (campaign text,slot bigint,day text,valid boolean,payload jsonb,PRIMARY KEY(campaign,slot))""")
            conn.execute("""INSERT INTO bob_improvement_observations
                SELECT 'c',n::bigint*30000,'day',n%9<>0,
                       jsonb_build_object('priceAt',n*100,'evidence',noise.body)
                FROM generate_series(0,8399) n CROSS JOIN (SELECT string_agg(md5(j::text),'') AS body
                    FROM generate_series(1,128) j) noise""")
            conn.execute('ANALYZE bob_improvement_observations')
            args=('c','day',0,8400*30000)
            def checked():
                original=conn.execute("""SELECT count(*),count(*) FILTER(WHERE valid),max(slot),
                    max((payload->>'priceAt')::double precision) FILTER(WHERE valid)
                    FROM bob_improvement_observations WHERE campaign=%s AND day>=%s AND slot>=%s AND slot<%s""",args).fetchone()
                self.assertEqual(o.observation_totals(conn,*args)['day'],original)

            checked()
            def measured():
                plan=conn.execute('EXPLAIN (ANALYZE,FORMAT JSON) '+o._BUCKET_SQL,
                                  (*args,'c',json.dumps(o._daily_prices))).fetchone()[0][0]
                nodes=[plan['Plan']]
                while nodes:
                    node=nodes.pop()
                    if node.get('Parent Relationship')=='SubPlan':
                        return node['Actual Loops']
                    nodes.extend(node.get('Plans',[]))
                self.fail('missing payload subquery')
            legacy_ms=conn.execute("""EXPLAIN (ANALYZE,FORMAT JSON) SELECT day,count(*),
                count(*) FILTER (WHERE valid),max(slot),max((payload->>'priceAt')::double precision)
                FILTER (WHERE valid) FROM bob_improvement_observations WHERE campaign=%s AND day>=%s
                AND slot>=%s AND slot<%s GROUP BY day""",args).fetchone()[0][0]['Execution Time']
            import time
            before_jit = conn.execute("SHOW jit").fetchone()[0]
            start = time.perf_counter()
            o.observation_totals(conn,*args)
            full_call_ms = (time.perf_counter() - start) * 1000
            self.assertEqual(conn.execute("SHOW jit").fetchone()[0], before_jit)
            conn.execute("SET LOCAL jit = off")
            warm_ms=conn.execute('EXPLAIN (ANALYZE,FORMAT JSON) '+o._BUCKET_SQL,
                                 (*args,'c',json.dumps(o._daily_prices))).fetchone()[0][0]['Execution Time']
            print(f'BOB_DAILY_SQL_TEST rows=8400 originalMs={legacy_ms} warmMs={warm_ms} fullCallMs={full_call_ms:.3f}',flush=True)
            self.assertEqual(measured(),0)
            conn.execute("""UPDATE bob_improvement_observations SET payload='{"priceAt":9999999}'
                WHERE slot=30000""")
            self.assertEqual(measured(),1)
            checked()
            conn.execute('DELETE FROM bob_improvement_observations WHERE slot=30000')
            checked()
            conn.execute("UPDATE bob_improvement_observations SET valid=false WHERE slot>=8300*30000")
            checked()

    def test_latest_ten_thousand_keep_tie_order_and_exclude_marker(self):
        import psycopg
        with psycopg.connect(os.environ['BOB_TEST_DATABASE_URL']) as conn:
            conn.execute("CREATE TEMP TABLE bob_self_heal_events(event_at timestamptz, kind text, code text, event_id int)")
            conn.execute("CREATE TEMP TABLE bob_training_problem_groups(episode int)")
            conn.execute("CREATE TEMP TABLE bob_test_repairs(status text)")
            now = at()
            conn.execute("""INSERT INTO bob_self_heal_events
                SELECT to_timestamp(%s/1000.0), CASE WHEN n = 2 THEN 'repair-verified' ELSE 'detected' END,
                    CASE WHEN n = 1 THEN 'excluded' ELSE 'same' END,n
                FROM generate_series(1,10001) n""", (now,))
            with patch('training_handoff.problem_groups',return_value=[]):
                report=o.repairs(conn,now)
            self.assertTrue(report['truncated'])
            self.assertEqual((report['episodes'],report['verified'],report['open']), (1,1,0))
            self.assertEqual(report['repeatedDetections'],9998)

    def test_real_error_groups_and_episodes(self):
        import psycopg,uuid,bob_repair_store,evidence_repair
        with psycopg.connect(os.environ['BOB_TEST_DATABASE_URL']) as conn:
            schema='operations_'+uuid.uuid4().hex
            conn.execute('CREATE SCHEMA '+schema);conn.execute('SET search_path TO '+schema)
            try:
                o.init(conn);bob_repair_store.init(conn);evidence_repair.init(conn)
                now=at();t=datetime.fromtimestamp(now/1000,timezone.utc)
                for i in range(10):
                    conn.execute('INSERT INTO bob_self_heal_events(event_id,event_at,kind,code) VALUES(%s,%s,%s,%s)',(str(i),t,'detected','market-worker-stopped'))
                conn.execute('INSERT INTO bob_self_heal_events(event_id,event_at,kind,code) VALUES(%s,%s,%s,%s)',('verified',t+timedelta(seconds=10),'repair-verified','market-worker-stopped'))
                for i in range(15):
                    conn.execute("INSERT INTO bob_test_repairs VALUES(%s,'signal','{}','escalated',3,%s,%s::jsonb)",(str(i),now,json.dumps(dict(reasons=['invalidStart'],history=[{'at':now}]))))
                r=o.repairs(conn,now+20000)
                self.assertEqual((r['episodes'],r['verified'],r['repeatedDetections']),(1,1,9))
                self.assertEqual((r['testProblemTypes'],r['testCases']),(1,15))
            finally:
                conn.rollback();conn.execute('DROP SCHEMA IF EXISTS '+schema+' CASCADE');conn.commit()

class CommitTelemetryTests(unittest.TestCase):
    def test_failed_commit_never_reports_persisted_success(self):
        import push_server
        from contextlib import contextmanager
        conn = Mock()
        conn.commit.side_effect = RuntimeError('commit failed')

        @contextmanager
        def database():
            yield conn

        with patch('closed_market_policy.closed_seconds', return_value=0), \
             patch('memory_watch.background_report_pressure', return_value=False), \
             patch.object(push_server.improvement_tracker, 'archive_review',
                          return_value={'persisted': True}) as archive, \
             patch.object(push_server, 'print', create=True) as emit:
            with self.assertRaisesRegex(RuntimeError, '^commit failed$'):
                push_server.run_improvement_review_once(database)
            archive.assert_called_once()
            conn.commit.assert_called_once_with()
            emit.assert_not_called()

    def test_successful_commit_reports_persisted_status_only_after_commit(self):
        import push_server
        from contextlib import contextmanager
        conn = Mock()
        committed = False
        status = {'persisted': True}

        def commit():
            nonlocal committed
            committed = True

        conn.commit.side_effect = commit

        @contextmanager
        def database():
            yield conn

        def check_emit(message, **kwargs):
            self.assertTrue(committed)
            self.assertTrue(message.startswith('BOB_IMPROVEMENT_STATUS '))
            self.assertEqual(json.loads(message.removeprefix('BOB_IMPROVEMENT_STATUS ')), status)
            self.assertEqual(kwargs, {'flush': True})

        with patch('closed_market_policy.closed_seconds', return_value=0), \
             patch('memory_watch.background_report_pressure', return_value=False), \
             patch.object(push_server.improvement_tracker, 'archive_review', return_value=status) as archive, \
             patch.object(push_server, 'print', create=True, side_effect=check_emit) as emit:
            self.assertEqual(push_server.run_improvement_review_once(database), status)
            archive.assert_called_once()
            conn.commit.assert_called_once_with()
            emit.assert_called_once_with('BOB_IMPROVEMENT_STATUS '+json.dumps(status, allow_nan=False), flush=True)


class WeekendReviewTests(unittest.TestCase):
    def test_friday_close_sunday_and_monday_reopening(self):
        import push_server
        from datetime import datetime
        from zoneinfo import ZoneInfo
        from unittest.mock import MagicMock
        database = MagicMock()
        for day, hour, expected in ((27,22,True),(27,23,False),(29,12,False),(30,0,True)):
            with self.subTest(day=day, hour=hour):
                stamp = datetime(2026,11,day,hour,tzinfo=ZoneInfo('Europe/Zurich')).timestamp()
                database.reset_mock()
                with patch('time.time', return_value=stamp), patch.dict(os.environ, clear=True), patch.object(
                    push_server.improvement_tracker, 'archive_review', return_value=None
                ) as report:
                    push_server.run_improvement_review_once(database)
                    self.assertEqual(database.called, expected)
                    self.assertEqual(report.called, expected)
