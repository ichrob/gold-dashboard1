import json
import unittest
from unittest.mock import Mock, patch
import bob_diagnostics as diagnostics
import bob_mcp
import research_readout as readout


class ResearchReadoutTests(unittest.TestCase):
    def test_saved_metrics_and_original_clocks_survive_without_private_fields(self):
        report=dict(mode='RESEARCH_ONLY',status='evaluated',approved=False,
            credentials='excluded-secret',closedBars=1000,rangeMs=[1,1000],
            outOfSampleByStrategy={'baseline':{'trades':30,'meanFoldNetPct':-.5}},
            learningCycle={'status':'shadow','proposal':{'strategy':'breakout','frozenAtBar':900,
                'protocol':{'baseline':'baseline','costBpsPerSide':{'standard':8,'stress':24}}},
                'prospective':{'sessions':2,'costScenarios':{'standard':{'candidate':{'index':1.01}}}}})
        conn=Mock();conn.execute.return_value.fetchall.return_value=[({'day':'2026-10-20',
            'calculatedAt':'original-clock','lastBarAt':1000,'report':report,'account':'excluded-account'},)]
        out=readout.read(conn);r=out['items'][0]
        self.assertEqual(r['calculatedAt'],'original-clock')
        self.assertEqual(r['report']['outOfSampleByStrategy']['baseline']['meanFoldNetPct'],-.5)
        self.assertEqual(r['report']['learningCycle']['proposal']['frozenAtBar'],900)
        self.assertNotIn('excluded',json.dumps(out))
        sql=conn.execute.call_args.args[0]
        self.assertTrue(sql.startswith('SELECT'));self.assertIn('LIMIT 1',sql)
        self.assertEqual(conn.execute.call_count,1)


    def test_read_only_self_review_survives_stored_projection(self):
        report={'learningCycle':{'selfReview':{'mode':'RESEARCH_ONLY',
            'status':'collecting','sessions':7,'automaticOrder':False,
            'comparedScenarios':{'standard':{'relativeDifferencePct':-1.2}},
            'password':'must-not-leak'}}}
        conn=Mock();conn.execute.return_value.fetchall.return_value=[({
            'day':'2026-10-22','calculatedAt':'2026-10-22T11:00:00Z',
            'report':report},)]
        result=readout.read(conn)['items'][0]['report']['learningCycle']['selfReview']
        self.assertEqual(result['status'],'collecting')
        self.assertEqual(result['sessions'],7)
        self.assertEqual(result['comparedScenarios']['standard']['relativeDifferencePct'],-1.2)
        self.assertFalse(result['automaticOrder'])
        self.assertNotIn('must-not-leak',json.dumps(result))

    def test_empty_archive_is_explicit(self):
        c=Mock();c.execute.return_value.fetchall.return_value=[]
        self.assertEqual(readout.read(c)['status'],'empty')

    def test_report_survives_dropping_large_details_and_history(self):
        stored={'status':'observed','items':[{'day':'2026-10-20','report':{'closedBars':1000}}]}
        original=diagnostics.collect({'simulationAndPush':lambda:{'status':'observed',
            'history':{'raw':'x'*20000},'details':{'raw':'x'*20000},'researchReports':stored}})
        request={'jsonrpc':'2.0','id':1,'method':'tools/call','params':{'name':'bob_diagnostics'}}
        with patch.object(bob_mcp,'_MAX_RESULT_BYTES',3000):
            _,response=bob_mcp.handle(request,Mock(),lambda:original)
        self.assertFalse(response['result']['isError'])
        result=json.loads(response['result']['content'][0]['text'])
        self.assertEqual(result['areas']['strategyReport'],stored)
        self.assertEqual(result['areas']['simulationAndPush']['omittedSections'],['history','details'])
        self.assertIn('history',original['areas']['simulationAndPush'])

    def test_existing_diagnostics_scope_still_required(self):
        req={'jsonrpc':'2.0','id':1,'method':'tools/call','params':{'name':'bob_diagnostics'}}
        _,res=bob_mcp.handle(req,Mock())
        self.assertTrue(res['result']['isError'])
        self.assertIn('insufficient_scope',res['result']['_meta']['mcp/www_authenticate'][0])

    def test_whole_simulation_omission_cannot_discard_research_report(self):
        stored={'status':'observed','items':[{'day':'2026-10-20'}]}
        source={'status':'observed','accounts':['x'*5000], 'researchReports':stored}
        original=diagnostics.collect({'simulationAndPush':lambda:source})
        reduced=diagnostics.bounded_report(original,2000)
        self.assertIn('simulationAndPush',reduced['omittedAreas'])
        self.assertEqual(reduced['areas']['strategyReport'],stored)
        self.assertIn('researchReports',source)

    def test_bounded_research_route_preserves_hourly_and_daily_independently(self):
        from unittest.mock import MagicMock
        conn=MagicMock()
        hourly={'status':'observed','items':[{'day':'2026-11-26'}]}
        daily={'status':'observed','day':'2026-11-26','reportStatus':'insufficient_data'}
        with patch.object(readout,'read',return_value=hourly.copy()), \
             patch('gold_api_research_service.summary',return_value={'status':'stored'}), \
             patch('gold_research_daily.diagnostic_summary',return_value=daily) as daily_read:
            out=readout.bounded_read(conn)
        self.assertEqual(out['items'],hourly['items'])
        self.assertEqual(out['intradayDailyReport'],daily)
        daily_read.assert_called_once_with(conn)
        self.assertEqual(conn.transaction.call_count,2)
        with patch.object(readout,'read',return_value=hourly.copy()), \
             patch('gold_api_research_service.summary',return_value={'status':'stored'}), \
             patch('gold_research_daily.diagnostic_summary',side_effect=RuntimeError('private-secret')):
            out=readout.bounded_read(conn)
        self.assertEqual(out['items'],hourly['items'])
        self.assertEqual(out['intradayDailyReport']['status'],'unavailable')
        self.assertNotIn('private-secret',json.dumps(out))

    def test_dedicated_scanner_reader_projects_both_reports_with_one_call(self):
        # Execute the actual function without importing/starting scanner workers.
        import ast
        from pathlib import Path
        from types import SimpleNamespace
        source=Path(__file__).with_name('server.py').read_text(encoding='utf-8')
        node=next(n for n in ast.parse(source).body
                  if isinstance(n,ast.FunctionDef) and n.name=='read_research_diagnostics_for_mcp')
        daily={'status':'observed','day':'2026-11-26'}
        hourly={'status':'observed','items':[],'intradayDailyReport':daily}
        reader=Mock(return_value=hourly)
        env=dict(bob_diagnostics=diagnostics,read_private_report_for_mcp=reader,
                 strategy_lab_background=SimpleNamespace(status=lambda:{}),
                 gold_research=SimpleNamespace(snapshot=lambda:{}))
        exec(compile(ast.Module(body=[node],type_ignores=[]),'server.py','exec'),env)
        result=env['read_research_diagnostics_for_mcp']()
        reader.assert_called_once_with('/research-status')
        areas=diagnostics.focused_report(result,'research')['areas']
        self.assertEqual(areas['intradayDailyReport'],daily)
        self.assertNotIn('intradayDailyReport',areas['strategyReport'])
        self.assertIn('intradayDailyReport',hourly)
        reader.return_value={'status':'observed','items':[]}
        areas=env['read_research_diagnostics_for_mcp']()['areas']
        self.assertEqual(areas['intradayDailyReport']['status'],'unavailable')

    def test_existing_extended_reader_exposes_stored_report(self):
        portfolios=Mock(POLICIES=[]);conn=Mock()
        conn.execute.return_value.fetchone.return_value=(0, 0)  # eligible and registered subscribers
        health=Mock();health.snapshot.return_value={}
        details={'status':'observed','areas':{'learning':{'status':'observed','items':[]}}}
        with patch.object(diagnostics,'stored_details',return_value=details), \
             patch('diagnostic_history.report',return_value={}),patch('signal_history.report',return_value={'records':[]}):
            out=diagnostics.push_snapshot(conn,Mock(),health,portfolios,extended=True)
        self.assertEqual(out['researchReports'],details['areas']['learning'])


if __name__=='__main__':unittest.main()
