"""Read-only, bounded comparison of shared paper gaps and prior 15m analysis logs."""
import json
import os
import unittest
import uuid
from decimal import Decimal
from unittest.mock import Mock
import bob_diagnostics as diag
import paper_gap_analysis_archive as archive


class _Transaction:
    def __enter__(self): return self
    def __exit__(self,*args): return False


def _cursor(*, rows=None, row=None):
    cursor=Mock()
    cursor.fetchall.return_value=[] if rows is None else rows
    cursor.fetchone.return_value=row
    return cursor


def _connection(key_rows, payload_row=None):
    conn=Mock()
    conn.transaction.return_value=_Transaction()
    conn.execute.side_effect=[_cursor(rows=key_rows),_cursor(row=payload_row)]
    return conn


def _cases(at):
    return [{'profile':'balanced','recentCases':{'status':'observed','items':[
        {'status':'inconclusive','events':[
            {'kind':'data-gap','recordedAt':at,'reason':'Do not show any raw reason'}]}]}}]


class PaperAnalysisArchiveTests(unittest.TestCase):
    def test_nearby_fresh_analysis_is_observation_not_execution(self):
        at=1000000
        conn=_connection([('analysis-1',Decimal('1002.5'),False,False)],
                         (Decimal('1002.5'),'true','true','998000'))
        out=archive.report(conn,_cases(at),now_ms=at+200000)
        entry=out['items'][0]
        self.assertEqual(out['counts']['nearby15mAnalysis'],1)
        self.assertEqual(out['counts']['readyFresh15mAnalysis'],1)
        self.assertEqual(entry['timeRelation'],'after-event')
        self.assertEqual(entry['deltaSeconds'],2.5)
        self.assertAlmostEqual(entry['sourceAgeAtAnalysisSeconds'],4.5)
        self.assertFalse(out['realOrders'])
        self.assertIn('another worker',out['note'])
        self.assertEqual(conn.execute.call_count,2)
        sql=conn.execute.call_args_list[0].args[0].upper()
        self.assertTrue(sql.lstrip().startswith('WITH'))
        self.assertIn('SELECT ',sql)
        self.assertNotIn('INSERT ',sql)
        self.assertNotIn('UPDATE ',sql)
        self.assertNotIn('DELETE ',sql)
        self.assertNotIn('Do not show any raw reason',json.dumps(out))
        self.assertIn('WITH BEFORE_KEYS AS MATERIALIZED',sql)
        self.assertEqual(sql.count('LIMIT 128'),2)
        self.assertEqual(conn.execute.call_args_list[0].args[1],
                         ((at-archive.WINDOW_MS)/1000,at/1000,at/1000,
                          (at+archive.WINDOW_MS)/1000,at/1000))

    def test_json_payload_work_is_separate_bounded_primary_key_pages(self):
        key_sql=' '.join(archive._KEY_SQL.upper().split())
        payload_sql=' '.join(archive._PAYLOAD_SQL.upper().split())
        self.assertNotIn('PAYLOAD',key_sql)
        self.assertNotIn('JOIN BOB_DIAGNOSTIC_HISTORY',key_sql)
        self.assertEqual(key_sql.count('LIMIT 129'),2)
        self.assertEqual(key_sql.count('LIMIT 128'),2)
        self.assertEqual(archive.CANDIDATES_PER_SIDE,128)
        self.assertEqual(archive.PAYLOAD_BATCH_SIZE,64)
        self.assertIn('UNNEST(%S::TEXT[]) WITH ORDINALITY',payload_sql)
        self.assertIn('CROSS JOIN LATERAL',payload_sql)
        self.assertIn('WHERE ID=WANTED.ID',payload_sql)
        self.assertEqual(payload_sql.count('LIMIT 1'),2)

    def test_exhausted_key_page_is_not_reported_as_no_15m_history(self):
        at=1000000
        conn=Mock()
        conn.transaction.return_value=_Transaction()
        # A 129th key proves that the bounded JSONB candidate page did not
        # cover the full 90-second window.  A valid 15m row may be just beyond
        # the page, so absence inside the page must remain explicitly unknown.
        conn.execute.return_value.fetchall.return_value=[(None,None,True,False)]
        out=archive.report(conn,_cases(at),now_ms=at+200000)
        self.assertEqual(out['status'],'partial')
        self.assertEqual(out['counts']['candidateLimitReached'],1)
        self.assertEqual(out['counts']['no15mAnalysisInWindow'],0)
        self.assertEqual(out['items'][0]['state'],'analysis-history-candidate-limit-reached')

    def test_payload_candidates_are_read_in_fixed_ordered_batches(self):
        at=1000000
        key_rows=[(f'analysis-{index:03d}',1000-index/1000,False,False)
                  for index in range(65)]
        conn=Mock()
        conn.transaction.return_value=_Transaction()
        conn.execute.side_effect=[_cursor(rows=key_rows),_cursor(row=None),
                                  _cursor(row=(999.936,'true','true','998000'))]
        out=archive.report(conn,_cases(at),now_ms=at+200000)
        self.assertEqual(out['counts']['nearby15mAnalysis'],1)
        self.assertEqual(conn.execute.call_count,3)
        first_ids=conn.execute.call_args_list[1].args[1][0]
        second_ids=conn.execute.call_args_list[2].args[1][0]
        self.assertEqual(len(first_ids),archive.PAYLOAD_BATCH_SIZE)
        self.assertEqual(len(second_ids),1)
        self.assertEqual(first_ids[0],'analysis-000')
        self.assertEqual(second_ids[0],'analysis-064')

    def test_unready_analysis_and_no_match_cannot_validate_exit(self):
        at=1000000
        conn=_connection([('analysis-1',1000.,False,False)],
                         (1000.,'false','false',None))
        out=archive.report(conn,_cases(at),now_ms=at+200000)
        self.assertEqual(out['counts']['readyFresh15mAnalysis'],0)
        self.assertEqual(out['items'][0]['ready'],False)
        self.assertIsNone(out['items'][0]['sourceAgeAtAnalysisSeconds'])
        conn.execute.reset_mock()
        conn.execute.side_effect=[_cursor(rows=[('analysis-1',1000.,False,False)]),
                                  _cursor(row=None)]
        out=archive.report(conn,_cases(at),now_ms=at+200000)
        self.assertEqual(out['counts']['no15mAnalysisInWindow'],1)

    def test_absent_history_and_exception_are_not_success(self):
        at=1000000
        conn=Mock()
        conn.transaction.return_value=_Transaction()
        conn.execute.side_effect=RuntimeError('sensitive exception')
        out=archive.report(conn,_cases(at),now_ms=at+200000)
        self.assertEqual(out['status'],'partial')
        self.assertEqual(out['counts']['queryUnavailable'],1)
        self.assertNotIn('sensitive exception',json.dumps(out))
        conn.execute.reset_mock()
        out=archive.report(conn,_cases(at),now_ms=at+archive.RETENTION_MS+1)
        self.assertEqual(out['counts']['outsideRetention'],1)
        conn.execute.assert_not_called()

    def test_repeated_account_clock_is_one_bounded_query(self):
        at=1000000
        conn=_connection([('analysis-1',999.,False,False)],
                         (999.,'true','true','NaN'))
        accounts=_cases(at)+[{**_cases(at)[0],'profile':'offensive'}]
        out=archive.report(conn,accounts,now_ms=at+200000)
        self.assertEqual(out['sampledDistinctClocks'],1)
        self.assertEqual(conn.execute.call_count,2)
        self.assertIsNone(out['items'][0]['sourceAgeAtAnalysisSeconds'])

    def test_projection_only_allowlisted_fields(self):
        sample={'status':'observed','accounts':_cases(1000000),
            'analysisGapArchive':{'status':'observed','readOnly':True,
                'secret':'do-not-copy','counts':{'nearby15mAnalysis':1,
                                                'candidateLimitReached':1,
                                                'secret':'do-not-copy'},
                'items':[{'eventAt':1000000,'state':'nearby-15m-analysis-observed',
                          'analysisAt':1002000,'ready':True,'priceFresh':True,
                          'secret':'do-not-copy'}]}}
        result=diag.simulation_evidence_snapshot(sample)
        self.assertEqual(result['analysisGapArchive']['counts']['nearby15mAnalysis'],1)
        self.assertEqual(result['analysisGapArchive']['counts']['candidateLimitReached'],1)
        self.assertNotIn('secret',json.dumps(result))
        self.assertNotIn('do-not-copy',json.dumps(result))


@unittest.skipUnless(os.environ.get('BOB_TEST_DATABASE_URL'),
                     'CI PostgreSQL integration')
class PaperAnalysisArchiveDatabaseTests(unittest.TestCase):
    def test_real_sql_fails_closed_when_15m_row_is_beyond_candidate_page(self):
        import psycopg
        from psycopg.types.json import Jsonb
        conn=psycopg.connect(os.environ['BOB_TEST_DATABASE_URL'],autocommit=True)
        schema='gap_analysis_'+uuid.uuid4().hex
        try:
            conn.execute('CREATE SCHEMA '+schema)
            conn.execute('SET search_path TO '+schema)
            conn.execute('''CREATE TABLE bob_diagnostic_history (
                id text primary key, stage text not null,
                observed_at double precision not null, payload jsonb not null)''')
            conn.execute('''CREATE INDEX bob_diagnostic_history_source_window
                ON bob_diagnostic_history(stage,observed_at)''')
            for index in range(129):
                conn.execute('INSERT INTO bob_diagnostic_history VALUES(%s,%s,%s,%s)',
                    (f'other-{index:03d}','analysis',999.999-index/1000,
                     Jsonb({'timeframe':'5m','result':{'ready':True}})))
            conn.execute('INSERT INTO bob_diagnostic_history VALUES(%s,%s,%s,%s)',
                ('hidden-15m','analysis',950.0,
                 Jsonb({'timeframe':'15m','result':{
                     'ready':True,'priceFresh':True,'dataAt':949000}})))

            out=archive.report(conn,_cases(1000000),now_ms=1200000)
            self.assertEqual(out['status'],'partial')
            self.assertEqual(out['counts']['candidateLimitReached'],1)
            self.assertEqual(out['counts']['nearby15mAnalysis'],0)
            self.assertEqual(out['counts']['no15mAnalysisInWindow'],0)
        finally:
            conn.execute('DROP SCHEMA IF EXISTS '+schema+' CASCADE')
            conn.close()

    def test_payload_page_uses_bounded_primary_key_lookups(self):
        import psycopg
        from psycopg.types.json import Jsonb
        conn=psycopg.connect(os.environ['BOB_TEST_DATABASE_URL'],autocommit=True)
        schema='gap_analysis_plan_'+uuid.uuid4().hex
        try:
            conn.execute('CREATE SCHEMA '+schema)
            conn.execute('SET search_path TO '+schema)
            conn.execute('''CREATE TABLE bob_diagnostic_history (
                id text primary key, stage text not null,
                observed_at double precision not null, payload jsonb not null)''')
            conn.execute('''CREATE INDEX bob_diagnostic_history_source_window
                ON bob_diagnostic_history(stage,observed_at)''')
            conn.execute('''INSERT INTO bob_diagnostic_history
                SELECT 'filler-' || value, 'health', value::double precision,
                    jsonb_build_object('timeframe','5m')
                FROM generate_series(1,20000) AS values(value)''')
            ids=[]
            for index in range(64):
                item_id=f'analysis-{index:03d}'
                ids.append(item_id)
                timeframe='15m' if index==40 else '5m'
                conn.execute('INSERT INTO bob_diagnostic_history VALUES(%s,%s,%s,%s)',
                    (item_id,'analysis',999.999-index/1000,
                     Jsonb({'timeframe':timeframe,'result':{
                         'ready':True,'priceFresh':True,'dataAt':998000}})))
            conn.execute('ANALYZE bob_diagnostic_history')

            raw=conn.execute('EXPLAIN (FORMAT JSON) '+archive._PAYLOAD_SQL,
                             (ids,)).fetchone()[0]
            nodes=[]
            def collect(node):
                nodes.append((node.get('Node Type'),node.get('Relation Name')))
                for child in node.get('Plans') or []:
                    collect(child)
            collect(raw[0]['Plan'])
            self.assertIn(('Index Scan','bob_diagnostic_history'),nodes)
            self.assertNotIn(('Seq Scan','bob_diagnostic_history'),nodes)

            out=archive.report(conn,_cases(1000000),now_ms=1200000)
            self.assertEqual(out['status'],'observed')
            self.assertEqual(out['counts']['nearby15mAnalysis'],1)
            self.assertEqual(out['counts']['queryUnavailable'],0)
        finally:
            conn.execute('DROP SCHEMA IF EXISTS '+schema+' CASCADE')
            conn.close()


if __name__=='__main__':
    unittest.main()
