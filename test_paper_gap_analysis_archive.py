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


def _cases(at):
    return [{'profile':'balanced','recentCases':{'status':'observed','items':[
        {'status':'inconclusive','events':[
            {'kind':'data-gap','recordedAt':at,'reason':'Do not show any raw reason'}]}]}}]


class PaperAnalysisArchiveTests(unittest.TestCase):
    def test_nearby_fresh_analysis_is_observation_not_execution(self):
        at=1000000
        conn=Mock()
        conn.transaction.return_value=_Transaction()
        conn.execute.return_value.fetchone.return_value=(Decimal('1002.5'),'true','true','998000',False,False)
        out=archive.report(conn,_cases(at),now_ms=at+200000)
        entry=out['items'][0]
        self.assertEqual(out['counts']['nearby15mAnalysis'],1)
        self.assertEqual(out['counts']['readyFresh15mAnalysis'],1)
        self.assertEqual(entry['timeRelation'],'after-event')
        self.assertEqual(entry['deltaSeconds'],2.5)
        self.assertAlmostEqual(entry['sourceAgeAtAnalysisSeconds'],4.5)
        self.assertFalse(out['realOrders'])
        self.assertIn('another worker',out['note'])
        self.assertEqual(conn.execute.call_count,1)
        sql=conn.execute.call_args.args[0].upper()
        self.assertTrue(sql.lstrip().startswith('WITH'))
        self.assertIn('SELECT ',sql)
        self.assertNotIn('INSERT ',sql)
        self.assertNotIn('UPDATE ',sql)
        self.assertNotIn('DELETE ',sql)
        self.assertNotIn('Do not show any raw reason',json.dumps(out))
        self.assertIn('WITH BEFORE_KEYS AS MATERIALIZED',sql)
        self.assertEqual(sql.count('LIMIT 128'),2)
        self.assertEqual(conn.execute.call_args.args[1],
                         ((at-archive.WINDOW_MS)/1000,at/1000,at/1000,
                          (at+archive.WINDOW_MS)/1000,at/1000))

    def test_json_payload_work_is_bounded_after_indexed_key_pages(self):
        sql=' '.join(archive._SQL.upper().split())
        before_json=sql.index("H.PAYLOAD->>'TIMEFRAME'")
        candidate_join=sql.index('JOIN BOB_DIAGNOSTIC_HISTORY H')
        self.assertGreater(before_json,candidate_join)
        self.assertEqual(sql.count('LIMIT 129'),2)
        self.assertEqual(sql.count('LIMIT 128'),2)
        self.assertEqual(archive.CANDIDATES_PER_SIDE,128)
        self.assertNotIn("PAYLOAD->>'TIMEFRAME'='15M' AND OBSERVED_AT",sql)

    def test_exhausted_key_page_is_not_reported_as_no_15m_history(self):
        at=1000000
        conn=Mock()
        conn.transaction.return_value=_Transaction()
        # A 129th key proves that the bounded JSONB candidate page did not
        # cover the full 90-second window.  A valid 15m row may be just beyond
        # the page, so absence inside the page must remain explicitly unknown.
        conn.execute.return_value.fetchone.return_value=(None,None,None,None,True,False)
        out=archive.report(conn,_cases(at),now_ms=at+200000)
        self.assertEqual(out['status'],'partial')
        self.assertEqual(out['counts']['candidateLimitReached'],1)
        self.assertEqual(out['counts']['no15mAnalysisInWindow'],0)
        self.assertEqual(out['items'][0]['state'],'analysis-history-candidate-limit-reached')

    def test_unready_analysis_and_no_match_cannot_validate_exit(self):
        at=1000000
        conn=Mock()
        conn.transaction.return_value=_Transaction()
        conn.execute.return_value.fetchone.return_value=(1000.,'false','false',None,False,False)
        out=archive.report(conn,_cases(at),now_ms=at+200000)
        self.assertEqual(out['counts']['readyFresh15mAnalysis'],0)
        self.assertEqual(out['items'][0]['ready'],False)
        self.assertIsNone(out['items'][0]['sourceAgeAtAnalysisSeconds'])
        conn.execute.return_value.fetchone.return_value=(None,None,None,None,False,False)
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
        conn=Mock()
        conn.transaction.return_value=_Transaction()
        conn.execute.return_value.fetchone.return_value=(999.,'true','true','NaN',False,False)
        accounts=_cases(at)+[{**_cases(at)[0],'profile':'offensive'}]
        out=archive.report(conn,accounts,now_ms=at+200000)
        self.assertEqual(out['sampledDistinctClocks'],1)
        self.assertEqual(conn.execute.call_count,1)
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


if __name__=='__main__':
    unittest.main()
