import copy
import json
import os
import time
import unittest
from unittest.mock import patch, MagicMock
import candle_reliability as c
import server
from test_ema200_history_backfill import candle_series,xaus_points

class ReliabilityTests(unittest.TestCase):
    def setUp(self):
        for name in ('_ROWS','_CHECKS','_STATS','_SAVED','_EVIDENCE_SCAN'):
            p=patch.object(c,name,{});p.start();self.addCleanup(p.stop)
        for name in ('_technical_history','_ema_backfill_series','_ema_backfill_attempted'):
            p=patch.object(server,name,{});p.start();self.addCleanup(p.stop)
    def rows(self,n=220):
        rows=candle_series(n,step=60000)
        for b in rows:b['source']=c.SOURCES['biquote']
        return rows
    def test_archive_rejects_changed_instrument_source_estimates_open_and_invalid(self):
        rows=self.rows()
        self.assertEqual(len(c.validated('biquote/1m',rows)),220)
        for field,value in [('instrument','GC=F'),('source',c.SOURCES['xaus']),('estimated',True),('providerIsOpen',True),('close',float('nan')),('openTime',time.time()*1000+60000)]:
            bad=copy.deepcopy(rows);bad[-1][field]=value
            with self.assertRaises(ValueError):c.validated('biquote/1m',bad)
    def test_retains_source_history_without_filling_internal_gaps(self):
        rows=self.rows()
        c.observe('biquote','1m',rows)
        current=rows[-100:];current.pop(-5)
        c.observe('biquote','1m',current)
        self.assertEqual(len(c._ROWS['biquote/1m']),219)
        c.observe('xaus','1m',rows)
        self.assertNotIn('xaus/1m',c._ROWS)
    def test_stale_original_clock_remains_stale_after_restart(self):
        rows=self.rows()
        for b in rows:b['openTime']-=600000
        def request(action,payload):return {'statistics':{}} if payload['key']=='statistics' else {'rows':rows if payload['key']=='biquote/1m' else []}
        import technical_candles
        with patch.object(c,'request',side_effect=request),patch.dict(technical_candles._cache,{},clear=True):
            c.restore(server)
            self.assertEqual(server.retain_technical_history('1m',[]),c.validated('biquote/1m',rows))
            self.assertEqual(c.classify(server.retain_technical_history('1m',[]),'1m',time.time()),'stale')
            self.assertEqual(technical_candles._cache['1m'][0],0)
    def test_racing_live_window_keeps_original_prefix_and_current_corrections(self):
        import technical_candles
        for source in ('biquote', 'xaus'):
            with self.subTest(source=source):
                key = source + '/4h'
                original = candle_series(229, step=4 * 3600000)
                for bar in original:
                    bar['source'] = c.SOURCES[source]
                saved = original[:-1]
                current = copy.deepcopy(original[-180:])
                del current[-8]  # A missing clock inside the new response stays missing.
                current[-2]['high'] += 7
                def request(action, payload):
                    return {'rows': saved if payload['key'] == key else []}
                with patch.object(c, 'request', side_effect=request), \
                     patch.dict(technical_candles._cache, {}, clear=True):
                    c.observe(source, '4h', current)
                    if source == 'biquote':
                        technical_candles._cache['4h'] = (123, current)
                    else:
                        server._ema_backfill_series['4h'] = current
                    c.restore(server)
                    actual = (technical_candles._cache['4h'][1] if source == 'biquote'
                              else server._ema_backfill_series['4h'])
                    self.assertEqual(len(actual), 228)
                    self.assertEqual(actual[-2]['high'], current[-2]['high'])
                    self.assertEqual(actual[-1]['openTime'], current[-1]['openTime'])
                    self.assertEqual(c._ROWS[key], c.validated(key, actual))
                    self.assertEqual(len(server.retain_technical_history('4h', [])), 228)
                    if source == 'biquote':
                        self.assertEqual(technical_candles._cache['4h'][0], 123)
                    actual[-1]['close'] += 1
                    self.assertNotEqual(actual[-1]['close'], c._ROWS[key][-1]['close'])

    def test_archive_prefix_read_is_bounded_and_falls_back_on_timeout(self):
        import psycopg
        conn = MagicMock()
        key = 'biquote/4h'
        rows = candle_series(205, step=4 * 3600000)
        for bar in rows:
            bar['source'] = c.SOURCES['biquote']
        current = c.validated(key, rows[-180:])
        records = [(bar['openTime'], bar) for bar in reversed(rows[:-180])]
        conn.execute.return_value.fetchall.return_value = records[:21]
        restored = c._read_ema_prefix(conn, key, current)
        self.assertEqual(restored, c.validated(key, rows[-200:]))
        self.assertEqual(conn.execute.call_args.args[1], (key, current[0]['openTime'], 21))
        conn.execute.side_effect = psycopg.errors.QueryCanceled('test timeout')
        self.assertIs(c._read_ema_prefix(conn, key, current), current)
        conn.reset_mock()
        self.assertIs(c._read_ema_prefix(conn, key, restored), restored)
        self.assertIs(c._read_ema_prefix(conn, 'biquote/1m', current), current)
        conn.execute.assert_not_called()

    def test_hourly_research_prefix_is_separate_bounded_and_unambiguous(self):
        conn = MagicMock()
        key = 'biquote/1h'
        rows = candle_series(600, step=3600000)
        for bar in rows:
            bar['source'] = c.SOURCES['biquote']
        current = c.validated(key, rows[-168:])
        records = [(bar['openTime'], bar) for bar in reversed(rows[:-168])]
        conn.execute.return_value.fetchall.return_value = records[:405]
        actual = c._read_ema_prefix(conn, key, current, research=True)
        self.assertEqual(actual, c.validated(key, rows[-572:]))
        self.assertEqual(conn.execute.call_args.args[1], (key, current[0]['openTime'], 405))
        conn.reset_mock()
        conn.execute.return_value.fetchall.return_value = records[:33]
        self.assertEqual(len(c._read_ema_prefix(conn, key, current)), 200)
        self.assertEqual(conn.execute.call_args.args[1][-1], 33)
        conn.execute.return_value.fetchall.return_value = records[:403] + [records[403], records[403]]
        self.assertEqual(len(c._read_ema_prefix(conn, key, current, research=True)), 571)
        conn.reset_mock()
        self.assertIs(c._read_ema_prefix(conn, 'biquote/4h', current, research=True), current)
        conn.execute.assert_not_called()

    def test_standby_warms_while_primary_is_healthy(self):
        rows=self.rows()
        for b in rows:b['source']=c.SOURCES['xaus']
        with patch.object(server,'fetch_json',return_value={'points':xaus_points(rows)}) as fetch:
            server._ema200_history_backfill('1m','',[],standby=True)
            server._ema200_history_backfill('1m','',[],standby=True)
        self.assertEqual(fetch.call_count,1)
        self.assertTrue(server._ema_backfill_series['1m'])
        self.assertIn('xaus/1m',c._ROWS)
    def test_failure_recovery_duration_and_unknown_restart_gap(self):
        row=c.transition(None,'current',100)
        row=c.transition(row,'stale',130)
        row=c.transition(row,'unavailable',160)
        row=c.transition(row,'current',190)
        self.assertEqual(row['incidents'],1)
        self.assertEqual(row['badSeconds'],60)
        row=c.transition(row,'current',500)
        self.assertEqual(row['unknownSeconds'],310)
        self.assertEqual(row['badSeconds'],60)
        row=c.transition(row,'paused',530)
        row=c.transition(row,'paused',560)
        self.assertEqual(row['incidents'],1)
    def test_empty_insufficient_stale_and_healthy_are_distinct(self):
        self.assertEqual(c.classify([],'1m',time.time()),'unavailable')
        self.assertEqual(c.classify(self.rows(20),'1m',time.time()),'incomplete')
        self.assertEqual(c.classify(self.rows(),'1m',time.time()),'current')
        wrong=self.rows();wrong[-1]['instrument']='GC=F'
        self.assertEqual(c.classify(wrong,'1m',time.time()),'incomplete')
        self.assertEqual(c.classify(self.rows(),'1m',time.time()+600),'stale')
    def test_archive_failure_cannot_break_source_observation(self):
        with patch.object(c,'request',side_effect=OSError('offline')) as req:
            c.observe('biquote','1m',self.rows())
            req.assert_not_called()
        self.assertTrue(c._ROWS)

    def test_identical_observations_reuse_checkpoint_but_corrected_ohlc_does_not(self):
        rows = self.rows()
        c.observe('biquote', '1m', rows)
        first = c._ROWS['biquote/1m']
        c.observe('biquote', '1m', copy.deepcopy(rows))
        self.assertIs(c._ROWS['biquote/1m'], first)
        correction = copy.deepcopy(rows)
        correction[-1]['high'] += 1
        c.observe('biquote', '1m', correction)
        self.assertIsNot(c._ROWS['biquote/1m'], first)
        self.assertEqual(c._ROWS['biquote/1m'][-1]['high'], correction[-1]['high'])
        self.assertEqual(first[-1]['high'], rows[-1]['high'])

    def test_cycle_does_not_deepcopy_immutable_checkpoint_rows(self):
        class ProtectedRows(list):
            def __deepcopy__(self, memo):
                raise AssertionError('unnecessary candle history deep copy')
        c._ROWS['biquote/1m'] = ProtectedRows(self.rows())
        with patch.object(c, 'request', return_value={'ok': True}) as req:
            c.cycle(server)
        self.assertEqual([call.args[1]['key'] for call in req.call_args_list],
                         ['biquote/1m', 'statistics'])

    def test_cycle_keeps_original_snapshot_during_concurrent_source_revision(self):
        rows = self.rows()
        c.observe('biquote', '1m', rows)
        correction = copy.deepcopy(rows)
        correction[-1]['high'] += 1
        delivered = []
        def request(action, payload):
            if payload['key'] == 'biquote/1m':
                delivered.append(payload['rows'][-1]['high'])
                if len(delivered) == 1:
                    c.observe('biquote', '1m', correction)
            return {'ok': True}
        with patch.object(c, 'request', side_effect=request):
            c.cycle(server)
            c.cycle(server)
        self.assertEqual(delivered, [rows[-1]['high'], correction[-1]['high']])

    def test_restored_rows_are_detached_from_mutable_analysis_caches(self):
        import technical_candles
        original = self.rows()
        xaus_rows = copy.deepcopy(original)
        for row in xaus_rows:
            row['source'] = c.SOURCES['xaus']
        def request(action, payload):
            key = payload['key']
            if key == 'statistics':
                return {'statistics': {}}
            return {'rows': original if key == 'biquote/1m' else
                    xaus_rows if key == 'xaus/1m' else []}
        with patch.object(c, 'request', side_effect=request), \
             patch.dict(technical_candles._cache, {}, clear=True):
            c.restore(server)
            biquote_archive = c._ROWS['biquote/1m']
            xaus_archive = c._ROWS['xaus/1m']
            source_biquote_high = biquote_archive[-1]['high']
            source_xaus_high = xaus_archive[-1]['high']
            technical_candles._cache['1m'][1][-1]['high'] += 2
            server._ema_backfill_series['1m'][-1]['high'] += 3
            self.assertEqual(biquote_archive[-1]['high'], source_biquote_high)
            self.assertEqual(xaus_archive[-1]['high'], source_xaus_high)

    def test_failed_series_does_not_starve_later_series_or_statistics(self):
        first = self.rows()
        second = copy.deepcopy(first)
        for row in second:
            row['source'] = c.SOURCES['xaus']
        c._ROWS.update({'biquote/1m': first, 'xaus/1m': second})
        calls = []
        def request(action, payload):
            calls.append(payload['key'])
            if payload['key'] == 'biquote/1m':
                raise OSError('transient timeout')
            return {'ok': True}
        with patch.object(c, 'request', side_effect=request):
            with self.assertRaises(OSError):
                c.cycle(server)
        self.assertEqual(calls, ['biquote/1m', 'xaus/1m', 'statistics'])
        self.assertNotIn('biquote/1m', c._SAVED)
        self.assertEqual(len(c._SAVED['xaus/1m']), 32)
        with patch.object(c, 'request', return_value={'ok': True}) as req:
            c.cycle(server)
        self.assertEqual([call.args[1]['key'] for call in req.call_args_list],
                         ['biquote/1m', 'statistics'])

    def test_only_acknowledged_identical_candles_skip_write(self):
        c._ROWS['biquote/1m'] = self.rows()
        with patch.object(c, 'request', return_value={'ok': False}):
            with self.assertRaises(ValueError):
                c.cycle(server)
        self.assertNotIn('biquote/1m', c._SAVED)
        with patch.object(c, 'request', return_value={'ok': True}) as req:
            c.cycle(server)
            req.reset_mock()
            c.cycle(server)
            self.assertEqual([call.args[1]['key'] for call in req.call_args_list], ['statistics'])
            c._ROWS['biquote/1m'][-1]['high'] += 1
            req.reset_mock()
            c.cycle(server)
            self.assertEqual([call.args[1]['key'] for call in req.call_args_list],
                             ['biquote/1m', 'statistics'])

    def test_evidence_batches_preserve_all_rows_without_partial_commit(self):
        conn = MagicMock()
        checkpoint = MagicMock()
        checkpoint.fetchone.return_value = None
        def execute(sql, params=None):
            if 'SELECT payload FROM bob_candle_checkpoints' in sql:
                return checkpoint
            result=MagicMock()
            result.fetchall.return_value=[]
            return result
        conn.execute.side_effect = execute
        rows = self.rows(600)
        c.handle(conn, 'write', {'key': 'biquote/1m', 'rows': rows})
        batches = [json.loads(call.args[1][1]) for call in conn.execute.call_args_list
                   if 'INSERT INTO bob_candle_evidence' in call.args[0]]
        self.assertEqual([len(batch) for batch in batches], [32] * 18 + [24])
        self.assertEqual([row for batch in batches for row in batch], c.validated('biquote/1m', rows))
        conn.commit.assert_not_called()
        conn.reset_mock()
        insert_count=0
        def fail_second_insert(sql, params=None):
            nonlocal insert_count
            if 'SELECT payload FROM bob_candle_checkpoints' in sql:
                return checkpoint
            if 'INSERT INTO bob_candle_evidence' in sql:
                insert_count+=1
                if insert_count==2:
                    raise OSError('second batch failed')
            result=MagicMock()
            result.fetchall.return_value=[]
            return result
        conn.execute.side_effect = fail_second_insert
        with self.assertRaises(OSError):
            c.handle(conn, 'write', {'key': 'biquote/1m', 'rows': rows})
        self.assertFalse(any('INSERT INTO bob_candle_checkpoints' in call.args[0]
                             for call in conn.execute.call_args_list))
        conn.commit.assert_not_called()

    def test_evidence_statement_work_stays_below_observed_timeout_batch(self):
        conn = MagicMock()
        checkpoint = MagicMock()
        checkpoint.fetchone.return_value = None
        recorded = MagicMock()
        recorded.fetchall.return_value = []
        rows = self.rows(600)
        executed = []
        def execute(sql, params=None):
            if 'SELECT payload FROM bob_candle_checkpoints' in sql:
                return checkpoint
            if 'JOIN LATERAL' in sql:
                return recorded
            if 'INSERT INTO bob_candle_evidence' in sql:
                batch = json.loads(params[1])
                executed.append(batch)
                if len(batch) > 32:
                    raise TimeoutError('simulated statement timeout under natural post-rollout load')
            return MagicMock()
        conn.execute.side_effect = execute
        c.handle(conn, 'write', {'key': 'biquote/1m', 'rows': rows})
        self.assertEqual([len(batch) for batch in executed], [32] * 18 + [24])
        self.assertEqual([row for batch in executed for row in batch],
                         c.validated('biquote/1m', rows))
        conn.commit.assert_not_called()

    def test_existing_evidence_prefilter_limits_advancing_series_work(self):
        conn = MagicMock()
        rows = c.validated('biquote/1m', self.rows(1209))
        stored = copy.deepcopy(rows[:-1])
        # Preserve a different revision at the same clock: it must not hide the
        # corrected incoming candle, while unchanged rows need no SQL insert.
        stored[-1]['high'] += 1
        checkpoint = MagicMock()
        checkpoint.fetchone.return_value = (stored,)
        inserted = []
        clock_queries = []
        def execute(sql, params=None):
            if 'SELECT payload FROM bob_candle_checkpoints' in sql:
                return checkpoint
            if 'JOIN LATERAL' in sql:
                batch=json.loads(params[0])
                self.assertLessEqual(len(batch),32)
                self.assertEqual(params[1],'biquote/1m')
                clock_queries.append([row['openTime'] for row in batch])
                matched = MagicMock()
                matched.fetchall.return_value = [(i,) for i,row in enumerate(batch,1)
                                                   if row in stored]
                return matched
            if 'INSERT INTO bob_candle_evidence' in sql:
                inserted.extend(json.loads(params[1]))
            return MagicMock()
        conn.execute.side_effect = execute
        c.handle(conn, 'write', {'key': 'biquote/1m', 'rows': rows})
        self.assertEqual(inserted, [rows[-2], rows[-1]])
        self.assertLessEqual(len(clock_queries), 2)
        self.assertEqual(sum(map(len,clock_queries)), 35)
        self.assertEqual(len(set(clock for batch in clock_queries for clock in batch)),34)
        self.assertEqual(sum('INSERT INTO bob_candle_evidence' in call.args[0]
                             for call in conn.execute.call_args_list), 1)
        checkpoint = [call for call in conn.execute.call_args_list
                      if 'INSERT INTO bob_candle_checkpoints' in call.args[0]]
        self.assertEqual(json.loads(checkpoint[0].args[1][2]), rows)
        conn.commit.assert_not_called()

    def test_recorded_clock_probe_avoids_revision_range_aggregation(self):
        conn = MagicMock()
        rows = c.validated('biquote/1m', self.rows(600))
        checkpoint = MagicMock()
        checkpoint.fetchone.return_value = (rows,)
        clock_queries = []
        def execute(sql, params=None):
            if 'SELECT payload FROM bob_candle_checkpoints' in sql:
                return checkpoint
            if 'JOIN LATERAL' in sql:
                clock_queries.append((sql, params))
                matched = MagicMock()
                matched.fetchall.return_value = [(i,) for i,row in
                    enumerate(json.loads(params[0]),1) if row in rows]
                return matched
            if 'BETWEEN' in sql or 'GROUP BY open_time' in sql:
                raise TimeoutError('production range aggregation regression')
            return MagicMock()
        conn.execute.side_effect = execute
        c.handle(conn, 'write', {'key': 'biquote/1m', 'rows': rows})
        self.assertEqual(len(clock_queries), 1)
        probed=[]
        for sql, params in clock_queries:
            self.assertIn('WITH ORDINALITY', sql)
            self.assertIn('SELECT candidate.ordinality', sql)
            self.assertIn('evidence.source_key=%s', sql)
            self.assertIn("evidence.open_time=(candidate.payload->>'openTime')::numeric::bigint", sql)
            self.assertIn('evidence.payload=candidate.payload', sql)
            self.assertIn('LIMIT 1', sql)
            self.assertNotIn('BETWEEN', sql)
            self.assertNotIn('GROUP BY', sql)
            batch=json.loads(params[0])
            self.assertLessEqual(len(batch),32)
            self.assertEqual(params[1], 'biquote/1m')
            probed.extend(row['openTime'] for row in batch)
        self.assertEqual(probed,[row['openTime'] for row in rows[:32]])
        self.assertFalse(any('INSERT INTO bob_candle_evidence' in call.args[0]
                             for call in conn.execute.call_args_list))
        conn.commit.assert_not_called()

    def test_scanner_series_http_failure_reports_bounded_context(self):
        from contextlib import redirect_stdout
        from io import StringIO
        from urllib.error import HTTPError

        c._ROWS['biquote/1m'] = self.rows()
        secret_url = 'https://private-user:SECRET@example.invalid/api'
        error = HTTPError(secret_url, 503, 'PRIVATE-TOKEN', None, None)
        def request(action, payload):
            if payload['key'] == 'statistics':
                return {'ok': True, 'statistics': {}}
            raise error
        out = StringIO()
        with patch.object(c, 'request', side_effect=request), redirect_stdout(out):
            with self.assertRaises(HTTPError):
                c.cycle(server)
        log = out.getvalue()
        self.assertIn('BOB_CANDLE_FAILURE stage=series key=biquote/1m', log)
        self.assertIn('rows=220', log)
        self.assertIn('http=503 error=HTTPError', log)
        self.assertNotIn('SECRET', log)
        self.assertNotIn('PRIVATE-TOKEN', log)
        self.assertNotIn('example.invalid', log)
        self.assertNotIn('https://', log)

    def test_negotiated_statistics_pair_preserves_observation_clocks(self):
        from types import SimpleNamespace
        server = SimpleNamespace(_live_cache={})
        now = time.time()
        requests = []
        def acknowledge(action, packet):
            requests.append(packet)
            return {'ok':True, 'acceptsObservationPair':True}
        with patch.object(c, 'request', side_effect=acknowledge), patch.object(c, '_ROWS', {}), \
             patch.object(c, '_BATCH_SUPPORTED', False), patch.object(c, '_LAST_STATS_ACK', None), \
             patch.object(c, '_PENDING_STATS', None), patch.object(c, '_STARTED', now - 1000):
            for delta in (0, 30, 60):
                c.cycle(server, now + delta, paused=True)
            self.assertEqual(len(requests), 2)
            packet = requests[-1]
            self.assertEqual(packet['previousObservation']['analysis/1m']['checkedAt'], now + 30)
            self.assertEqual(packet['statistics']['analysis/1m']['checkedAt'], now + 60)
            self.assertNotIn('availabilityHours', packet['statistics']['analysis/1m'])
            c.cycle(server, now + 90, paused=False)
            self.assertEqual(len(requests), 3)

    def test_statistics_write_error_identified_without_payload(self):
        from contextlib import redirect_stdout
        from io import StringIO

        with patch.object(c, 'request',
                          side_effect=ValueError('PRIVATE JSON payload')), \
             redirect_stdout(StringIO()) as out:
            with self.assertRaises(ValueError):
                c.cycle(server)
        self.assertIn('BOB_CANDLE_FAILURE stage=statistics key=statistics', out.getvalue())
        self.assertIn('http=none error=ValueError', out.getvalue())
        self.assertNotIn('PRIVATE JSON', out.getvalue())

    def test_sql_evidence_and_checkpoint_failures_identify_stage(self):
        from contextlib import redirect_stdout
        from io import StringIO

        rows = self.rows()
        conn = MagicMock()
        conn.execute.side_effect = RuntimeError('PRIVATE-SQL-ERROR')
        with redirect_stdout(StringIO()) as out, self.assertRaises(RuntimeError):
            c.handle(conn, 'write', {'key': 'biquote/1m', 'rows': rows})
        log = out.getvalue()
        self.assertIn('BOB_CANDLE_WRITE stage=evidence batch=lookup', log)
        self.assertIn('BOB_CANDLE_FAILURE stage=evidence key=biquote/1m rows=220', log)
        self.assertNotIn('PRIVATE-SQL-ERROR', log)
        conn = MagicMock()
        checkpoint = MagicMock()
        checkpoint.fetchone.return_value = None
        def fail_checkpoint(sql, params=None):
            if 'SELECT payload FROM bob_candle_checkpoints' in sql:
                return checkpoint
            if 'INSERT INTO bob_candle_checkpoints' in sql:
                raise RuntimeError('PRIVATE CHECKPOINT')
            result=MagicMock()
            result.fetchall.return_value=[]
            return result
        conn.execute.side_effect = fail_checkpoint
        with redirect_stdout(StringIO()) as out, self.assertRaises(RuntimeError):
            c.handle(conn, 'write', {'key': 'biquote/1m', 'rows': rows})
        self.assertIn('BOB_CANDLE_FAILURE stage=checkpoint key=biquote/1m rows=220',
                      out.getvalue())
        self.assertNotIn('PRIVATE CHECKPOINT', out.getvalue())

    def test_lookup_failure_identifies_bounded_subphase(self):
        from contextlib import redirect_stdout
        from io import StringIO

        rows = self.rows()
        checkpoint = MagicMock()
        checkpoint.fetchone.return_value = None
        conn = MagicMock()
        conn.execute.side_effect = [checkpoint, RuntimeError('PRIVATE CLOCK SQL')]
        with redirect_stdout(StringIO()) as out, self.assertRaises(RuntimeError):
            c.handle(conn, 'write', {'key': 'biquote/1m', 'rows': rows})
        log = out.getvalue()
        self.assertIn('BOB_CANDLE_WRITE stage=evidence batch=lookup phase=clocks', log)
        self.assertIn('error=RuntimeError', log)
        self.assertNotIn('PRIVATE CLOCK SQL', log)

    def test_failure_context_rejects_unknown_keys_and_http_values(self):
        from contextlib import redirect_stdout
        from io import StringIO

        private = RuntimeError('CREDENTIALS NOT FOR LOG')
        private.code = 200
        with redirect_stdout(StringIO()) as out:
            c._safe_failure('unexpected', 'secret/symbol', 10000, time.perf_counter(),
                            private, batch=9999)
        result = out.getvalue()
        self.assertIn('stage=unknown key=unknown rows=0', result)
        self.assertIn('http=none error=RuntimeError', result)
        self.assertNotIn('secret/symbol', result)
        self.assertNotIn('CREDENTIALS', result)
        self.assertNotIn('batch=', result)


@unittest.skipUnless(os.environ.get('BOB_TEST_DATABASE_URL'),'PostgreSQL integration')
class DatabaseTests(unittest.TestCase):
    def test_migration_and_retries_preserve_observations_without_row_rewrites(self):
        import psycopg
        with psycopg.connect(os.environ['BOB_TEST_DATABASE_URL']) as conn:
            schema = 'source_rows_' + str(time.time_ns())
            conn.execute('CREATE SCHEMA '+schema)
            conn.execute('SET search_path TO '+schema)
            c.init(conn)
            now = time.time()
            packet = {'key':'statistics', 'ownerStartedAt':now-100, 'statistics':{
                key:{'checkedAt':now-30, 'state':'current'} for key in ('analysis/1m','biquote/1m')}}
            with patch.dict(os.environ, BOB_SOURCE_ROWS_ENABLE='0'):
                legacy = c.handle(conn,'write',packet)['statistics']
            with patch.dict(os.environ, BOB_SOURCE_ROWS_ENABLE='1'):
                self.assertEqual(c.handle(conn,'write',packet)['statistics'], legacy)
            def versions():
                return dict(conn.execute('SELECT source,ctid::text FROM bob_source_state'))
            original = versions()
            self.assertEqual(c.handle(conn,'write',packet)['acceptedObservations'],0)
            self.assertEqual(versions(),original)
            del packet['statistics']['biquote/1m']
            packet['statistics']['analysis/1m']['checkedAt'] = now
            fresh = c.handle(conn,'write',packet)
            self.assertEqual(fresh['acceptedObservations'],1)
            self.assertEqual(fresh['statistics'],c.handle(conn,'read',{'key':'statistics'})['statistics'])
            self.assertEqual(versions()['biquote/1m'],original['biquote/1m'])
            self.assertNotEqual(versions()['analysis/1m'],original['analysis/1m'])
            conn.rollback()

    def test_short_4h_checkpoint_restores_only_unambiguous_originals(self):
        import psycopg
        schema = 'candle_prefix_' + str(time.time_ns())
        with psycopg.connect(os.environ['BOB_TEST_DATABASE_URL']) as conn:
            conn.execute('CREATE SCHEMA ' + schema)
            conn.execute('SET search_path TO ' + schema)
            c.init(conn)
            rows = candle_series(225, step=4 * 3600000)
            for bar in rows:
                bar['source'] = c.SOURCES['biquote']
            key = 'biquote/4h'
            c.handle(conn, 'write', {'key': key, 'rows': rows})
            # Reproduce an old 180-bar checkpoint with the full archive intact.
            conn.execute('UPDATE bob_candle_checkpoints SET payload=%s::jsonb WHERE key=%s',
                         (json.dumps(c.validated(key, rows[-180:])), key))
            self.assertEqual(c.handle(conn, 'read', {'key': key})['rows'],
                             c.validated(key, rows[-200:]))
            # Two recorded revisions for the 20th preceding clock. The
            # extra SQL row must reveal the ambiguity precisely at the limit.
            ambiguous = rows[-200]['openTime']
            conn.execute("""INSERT INTO bob_candle_evidence(source_key,open_time,fingerprint,payload)
                SELECT source_key,open_time,'another-revision',
                    jsonb_set(payload,'{high}',to_jsonb(9000.0))
                FROM bob_candle_evidence WHERE source_key=%s AND open_time=%s""", (key, ambiguous))
            self.assertEqual(c.handle(conn, 'read', {'key': key})['rows'],
                             c.validated(key, rows[-199:]))
            self.assertEqual(conn.execute('SELECT jsonb_array_length(payload) FROM '
                                          'bob_candle_checkpoints WHERE key=%s',(key,)).fetchone()[0], 180)
            conn.execute('DROP SCHEMA ' + schema + ' CASCADE')

    def test_repeated_checkpoint_skips_insert_attempts_but_preserves_revisions(self):
        import psycopg
        schema='candle_delta_'+str(time.time_ns())
        with psycopg.connect(os.environ['BOB_TEST_DATABASE_URL']) as conn:
            conn.execute('CREATE SCHEMA '+schema)
            conn.execute('SET search_path TO '+schema)
            c.init(conn)
            # BEFORE INSERT also fires for ON CONFLICT DO NOTHING. Count the
            # attempted writes, not just the final row count, to reproduce the
            # redundant write path on a mostly unchanged checkpoint.
            conn.execute('CREATE TABLE insert_attempts (n integer NOT NULL)')
            conn.execute('INSERT INTO insert_attempts VALUES (0)')
            conn.execute('''CREATE FUNCTION count_attempt() RETURNS trigger
                LANGUAGE plpgsql AS $$ BEGIN
                    UPDATE insert_attempts SET n=n+1;
                    RETURN NEW;
                END $$''')
            conn.execute('''CREATE TRIGGER count_attempt BEFORE INSERT
                ON bob_candle_evidence FOR EACH ROW EXECUTE FUNCTION count_attempt()''')
            rows=candle_series(600,step=60000)
            for row in rows:row['source']=c.SOURCES['biquote']
            def write(data):
                conn.execute('UPDATE insert_attempts SET n=0')
                c.handle(conn,'write',{'key':'biquote/1m','rows':data})
                return conn.execute('SELECT n FROM insert_attempts').fetchone()[0]
            self.assertEqual(write(rows),600)
            self.assertEqual(write(rows),0)
            changed=copy.deepcopy(rows)
            changed[-1]['high']+=1
            self.assertEqual(write(changed),1)
            self.assertEqual(conn.execute('SELECT count(*) FROM bob_candle_evidence').fetchone()[0],601)
            self.assertEqual(c.handle(conn,'read',{'key':'biquote/1m'})['rows'],
                             c.validated('biquote/1m',changed))
            # Returning an older known revision cannot discard either original.
            self.assertEqual(write(rows),0)
            self.assertEqual(conn.execute('SELECT count(*) FROM bob_candle_evidence').fetchone()[0],601)
            # A missing evidence row must be backfilled even if the checkpoint
            # already contains the same payload (e.g. an older installation).
            conn.execute('DELETE FROM bob_candle_evidence WHERE open_time=%s',(rows[96]['openTime'],))
            self.assertEqual(write(rows),1)
            # Checkpoint failure must roll back new evidence with it.
            conn.execute('''CREATE FUNCTION fail_checkpoint() RETURNS trigger
                LANGUAGE plpgsql AS $$ BEGIN RAISE EXCEPTION 'test rollback'; END $$''')
            conn.execute('''CREATE TRIGGER fail_checkpoint BEFORE INSERT OR UPDATE
                ON bob_candle_checkpoints FOR EACH ROW EXECUTE FUNCTION fail_checkpoint()''')
            newer=copy.deepcopy(rows)
            newer[-1]['high']+=2
            with self.assertRaises(psycopg.errors.RaiseException):
                with conn.transaction():
                    write(newer)
            self.assertEqual(conn.execute('SELECT count(*) FROM bob_candle_evidence').fetchone()[0],601)
            self.assertEqual(c.handle(conn,'read',{'key':'biquote/1m'})['rows'],
                             c.validated('biquote/1m',rows))
            conn.execute('DROP SCHEMA '+schema+' CASCADE')

    def test_integral_float_clock_reuses_existing_revision(self):
        import psycopg
        schema = 'candle_float_clock_' + str(time.time_ns())
        key = 'biquote/1m'
        row = candle_series(1, step=60000)[0]
        row['source'] = c.SOURCES['biquote']
        row['openTime'] = int(row['openTime'])
        with psycopg.connect(os.environ['BOB_TEST_DATABASE_URL']) as conn, patch.object(c, '_EVIDENCE_SCAN', {}):
            conn.execute('CREATE SCHEMA ' + schema)
            conn.execute('SET search_path TO ' + schema)
            c.init(conn)
            c.handle(conn, 'write', {'key': key, 'rows': [row]})
            scaled = dict(row, openTime=float(row['openTime']))
            c.handle(conn, 'write', {'key': key, 'rows': [scaled]})
            for invalid in (row['openTime'] + 0.5, str(row['openTime'])):
                with self.assertRaises(ValueError):
                    c.handle(conn, 'write', {'key': key, 'rows': [dict(row, openTime=invalid)]})
            stored = conn.execute('SELECT open_time FROM bob_candle_evidence WHERE source_key=%s', (key,)).fetchall()
            self.assertEqual(stored, [(row['openTime'],)])
            conn.execute('DROP SCHEMA ' + schema + ' CASCADE')

    def test_bounded_evidence_match_with_many_revisions_and_numeric_scale(self):
        import psycopg
        schema = 'candle_many_revisions_' + str(time.time_ns())
        key = 'biquote/1m'
        rows = candle_series(64, step=60000)
        for row in rows:
            row['source'] = c.SOURCES['biquote']
        # An integer in the candidate and a scaled JSONB number in legacy
        # evidence must compare equal without relying on fingerprint text.
        rows[0]['high'] = 1000000000
        clock = rows[0]['openTime']
        with psycopg.connect(os.environ['BOB_TEST_DATABASE_URL']) as conn, patch.object(c, '_EVIDENCE_SCAN', {}):
            conn.execute('CREATE SCHEMA ' + schema)
            conn.execute('SET search_path TO ' + schema)
            c.init(conn)
            c.handle(conn, 'write', {'key': key, 'rows': rows})
            conn.execute("""UPDATE bob_candle_evidence SET fingerprint='legacy-exact',
                payload=jsonb_set(payload,'{high}','1000000000.000'::jsonb)
                WHERE source_key=%s AND open_time=%s""", (key, clock))
            conn.execute("""INSERT INTO bob_candle_evidence(source_key,open_time,fingerprint,payload)
                SELECT e.source_key,e.open_time,'legacy-other-' || n,
                    jsonb_set(e.payload,'{high}',to_jsonb(1000000000::bigint+n))
                FROM bob_candle_evidence e CROSS JOIN generate_series(1,128) n
                WHERE e.source_key=%s AND e.open_time=%s AND e.fingerprint='legacy-exact'""",
                (key, clock))
            def count():
                return conn.execute('SELECT count(*) FROM bob_candle_evidence WHERE source_key=%s AND open_time=%s',
                                    (key, clock)).fetchone()[0]
            self.assertEqual(count(),129)
            # Only run execution-plan measurements on the already isolated CI
            # PostgreSQL test database, never against the production report path.
            if os.environ.get('GITHUB_ACTIONS') == 'true' and conn.info.dbname == 'bob_auth_test':
                self.assertEqual(conn.execute('SELECT current_schema()').fetchone()[0], schema)
                batch = c.validated(key, rows)[:32]
                clocks = [row['openTime'] for row in batch]
                clock_sql = """SELECT candidate.open_time
                    FROM unnest(%s::bigint[]) AS candidate(open_time)
                    JOIN LATERAL (SELECT 1 FROM bob_candle_evidence evidence
                        WHERE evidence.source_key=%s
                            AND evidence.open_time=candidate.open_time
                        LIMIT 1) found ON TRUE"""
                old_sql = """SELECT open_time,payload FROM bob_candle_evidence
                    WHERE source_key=%s AND open_time=ANY(%s)"""
                new_sql = """SELECT candidate.ordinality
                    FROM jsonb_array_elements(%s::jsonb) WITH ORDINALITY
                        AS candidate(payload,ordinality)
                    JOIN LATERAL (SELECT 1 FROM bob_candle_evidence evidence
                        WHERE evidence.source_key=%s
                            AND evidence.open_time=(candidate.payload->>'openTime')::numeric::bigint
                            AND evidence.payload=candidate.payload
                        LIMIT 1) found ON TRUE"""
                encoded = json.dumps(batch, allow_nan=False)
                def old_lookup():
                    recorded = [r[0] for r in conn.execute(clock_sql, (clocks,key)).fetchall()]
                    stored = conn.execute(old_sql, (key,recorded)).fetchall()
                    known = {}
                    for at, payload in stored:
                        known.setdefault(at, []).append(payload)
                    return {i for i,row in enumerate(batch,1)
                            if any(saved == row for saved in known.get(row['openTime'], []))}, stored
                def new_lookup():
                    matched = conn.execute(new_sql, (encoded,key)).fetchall()
                    return {r[0] for r in matched}, matched
                # Alternate execution order, use medians, and never assert a
                # noisy absolute time threshold. Response size is reserialized
                # decoded JSON, NOT wire bytes or resident memory.
                times = {'old': [], 'new': []}
                sizes = {}
                counts = {}
                for order in (('old','new'), ('new','old'), ('old','new')):
                    for label in order:
                        began = time.perf_counter()
                        matched, transferred = (old_lookup if label == 'old' else new_lookup)()
                        times[label].append((time.perf_counter()-began)*1000)
                        self.assertEqual(matched, set(range(1,len(batch)+1)))
                        sizes[label] = len(json.dumps(transferred,allow_nan=False).encode())
                        counts[label] = len(transferred)
                self.assertEqual(counts['new'],32)
                self.assertEqual(counts['old'],160)
                self.assertLess(sizes['new'],sizes['old'])
                def plan(sql, params):
                    data = conn.execute('EXPLAIN (ANALYZE, BUFFERS, FORMAT JSON) '+sql,params).fetchone()[0][0]
                    node = data['Plan']
                    return {'executionMs': data['Execution Time'],
                            'planningMs': data.get('Planning Time'),
                            'actualRows': node['Actual Rows'],
                            'sharedHitBlocks': node.get('Shared Hit Blocks',0),
                            'sharedReadBlocks': node.get('Shared Read Blocks',0),
                            'localHitBlocks': node.get('Local Hit Blocks',0),
                            'localReadBlocks': node.get('Local Read Blocks',0),
                            'tempReadBlocks': node.get('Temp Read Blocks',0),
                            'tempWrittenBlocks': node.get('Temp Written Blocks',0)}
                plans = {'oldClock':plan(clock_sql,(clocks,key)),
                         'oldRevision':plan(old_sql,(key,clocks)),
                         'new':plan(new_sql,(encoded,key))}
                print('BOB_CANDLE_EVIDENCE_LOOKUP_PLAN '+json.dumps({
                    'status':'observed','scope':'isolated-ci-synthetic-warm',
                    'candidates':len(batch),'extraRevisions':128,
                    'decodedRows':counts,'reserializedBytes':sizes,
                    'medianClientMs':{k:sorted(v)[1] for k,v in times.items()},
                    'plans':plans},sort_keys=True,allow_nan=False),flush=True)
            else:
                print('BOB_CANDLE_EVIDENCE_LOOKUP_PLAN status=not-run-isolated-ci-required',flush=True)
            c.handle(conn, 'write', {'key': key, 'rows': rows})
            self.assertEqual(count(),129)
            # Keep a matching payload in another source, but remove the exact
            # match here. None of the 128 other revisions may mask the gap.
            conn.execute("""INSERT INTO bob_candle_evidence(source_key,open_time,fingerprint,payload)
                SELECT 'xaus/1m',open_time,fingerprint,payload FROM bob_candle_evidence
                WHERE source_key=%s AND open_time=%s AND fingerprint='legacy-exact'""", (key, clock))
            conn.execute("""DELETE FROM bob_candle_evidence
                WHERE source_key=%s AND open_time=%s AND fingerprint='legacy-exact'""", (key, clock))
            self.assertEqual(count(),128)
            c._EVIDENCE_SCAN.clear()
            c.handle(conn, 'write', {'key': key, 'rows': rows})
            self.assertEqual(count(),129)
            self.assertEqual(conn.execute("""SELECT count(*) FROM bob_candle_evidence
                WHERE source_key=%s AND open_time=%s AND payload=%s::jsonb""",
                (key, clock, json.dumps(c.validated(key, rows)[0]))).fetchone()[0],1)
            self.assertEqual(c.handle(conn, 'read', {'key': key})['rows'], c.validated(key, rows))
            conn.execute('DROP SCHEMA ' + schema + ' CASCADE')

    def test_restart_archive_and_monitor_fence(self):
        import psycopg
        schema='candles_'+str(time.time_ns())
        with psycopg.connect(os.environ['BOB_TEST_DATABASE_URL']) as conn:
            conn.execute('CREATE SCHEMA '+schema);conn.execute('SET search_path TO '+schema)
            c.init(conn)
            rows=candle_series(220,step=60000)
            for b in rows:b['source']=c.SOURCES['biquote']
            c.handle(conn,'write',{'key':'biquote/1m','rows':rows})
            c.handle(conn,'write',{'key':'biquote/1m','rows':rows[:-1]})
            self.assertEqual(len(c.handle(conn,'read',{'key':'biquote/1m'})['rows']),220)
            now=time.time()
            def write(owner,state,at):
                return c.handle(conn,'write',{'key':'statistics','ownerStartedAt':owner,'statistics':{'analysis/1m':{'state':state,'checkedAt':at}}})
            write(now-100,'stale',now-60)
            recovered=write(now-50,'current',now-30)
            self.assertEqual(recovered['statistics']['analysis/1m']['badSeconds'],30)
            ignored=write(now-100,'stale',now)
            self.assertEqual(ignored['statistics']['analysis/1m']['state'],'current')
            packet = {'key':'statistics', 'ownerStartedAt':now-50,
                      'previousObservation':{'analysis/1m':{'state':'incomplete','checkedAt':now-15}},
                      'statistics':{'analysis/1m':{'state':'current','checkedAt':now}}}
            for _ in range(2):
                reply = c.handle(conn, 'write', packet)
                self.assertTrue(reply['acceptsObservationPair'])
                self.assertEqual(reply['statistics']['analysis/1m']['badSeconds'], 45)
        with psycopg.connect(os.environ['BOB_TEST_DATABASE_URL']) as conn:
            conn.execute('SET search_path TO '+schema)
            self.assertEqual(len(c.handle(conn,'read',{'key':'biquote/1m'})['rows']),220)
            self.assertEqual(c.handle(conn,'read',{'key':'statistics'})['statistics']['analysis/1m']['incidents'],2)
            conn.execute('DROP SCHEMA '+schema+' CASCADE')
