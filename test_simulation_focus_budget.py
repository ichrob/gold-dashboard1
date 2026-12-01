"""Keep bounded simulation account evidence ahead of optional research history."""
import copy
import json
import unittest

import bob_diagnostics as diagnostics


class FocusedSimulationBudgetTests(unittest.TestCase):
    def test_risk_loss_brief_preserves_observed_causes_without_raw_history(self):
        loss = dict(status='descriptive-only', startedAt=1000,
                    lastClosedAt=2000, closed=4, totalStudyClosures=8,
                    coverageComplete=False, observedPricesOnly=True,
                    netEur=-12.5, assumedCostsEur=9.0,
                    costTurnedGrossGainIntoLoss=2, observedStopRiskExceeded=1,
                    byExit={'no-progress-observed': {'closed': 3, 'losses': 2,
                                                     'netEur': -8.0, 'raw': 'private'},
                            'unrecognized': {'closed': 99}},
                    byDirection={'LONG': {'closed': 4, 'losses': 3,
                                          'netEur': -12.5}},
                    rawHistory=['H' * 30000], automaticPolicyChanges=True)
        source = {'riskBudgetStudy': {'status': 'collecting', 'arms': [
            {'arm': 'control3', 'closed': 8, 'lossLearning': loss},
            {'arm': 'extended5', 'closed': 0, 'lossLearning': {
                'status': 'awaiting-instrumented-closures', 'closed': 0,
                'totalStudyClosures': 0}},
            {'arm': 'researchOnly', 'lossLearning': None}]}}
        original = copy.deepcopy(source)
        brief = diagnostics.risk_study_brief(source)
        control, waiting, missing = [arm['lossLearning'] for arm in brief['arms']]
        self.assertEqual(control['costTurnedGrossGainIntoLoss'], 2)
        self.assertEqual(control['lastClosedAt'], 2000)
        self.assertEqual(control['totalStudyClosures'], 8)
        self.assertFalse(control['coverageComplete'])
        self.assertFalse(control['automaticPolicyChanges'])
        self.assertFalse(control['causalConclusion'])
        self.assertEqual(control['byExit'], {'no-progress-observed': {
            'closed': 3, 'losses': 2, 'netEur': -8.0}})
        self.assertEqual(control['byDirection']['LONG']['netEur'], -12.5)
        self.assertNotIn('rawHistory', control)
        self.assertEqual(waiting['status'], 'awaiting-instrumented-closures')
        self.assertNotIn('assumedCostsEur', waiting)
        self.assertEqual(missing, {'status': 'unavailable'})
        self.assertEqual(source, original)
        self.assertLess(len(json.dumps(brief)), 3000)

    def test_risk_loss_brief_does_not_invent_missing_or_nonfinite_counts(self):
        source = {'riskBudgetStudy': {'status': 'collecting', 'arms': [
            {'arm': 'control3', 'lossLearning': {'status': 'descriptive-only',
                'closed': float('nan'), 'assumedCostsEur': float('inf'),
                'observedStopRiskExceeded': True, 'coverageComplete': 'false'}},
            {'arm': 'extended5'}, {'arm': 'extended5'}]}}
        result = diagnostics.risk_study_brief(source)
        self.assertEqual(len(result['arms']), 1)
        loss = result['arms'][0]['lossLearning']
        for key in ('closed', 'assumedCostsEur', 'observedStopRiskExceeded',
                    'coverageComplete', 'costTurnedGrossGainIntoLoss'):
            self.assertNotIn(key, loss)

    def test_optional_comparisons_do_not_evict_virtual_accounts(self):
        original = {
            'readOnly': True, 'realOrders': False,
            'areas': {
                'comparisonEvidence': {'status': 'observed', 'historical': 'H' * 14000},
                'riskPaper': {'status': 'observed', 'detail': 'R' * 9500},
                'newStudiesBrief': {'status': 'observed', 'details': 'N' * 7500},
                'simulationAndPush': {
                    'status': 'observed',
                    'paper': {'state': 'paused'},
                    'accounts': [
                        {'profile': 'paper-%02d' % i, 'status': 'running',
                         'cash': 1000.0, 'equity': 1010.0,
                         'costsDebitedEur': 3.2,
                         'lastTradingEntryBlockCode': 'no-confirmed-plan'}
                        for i in range(11)],
                    'push': {'activeMonitors': 1}
                },
                'paperProfitEvidence': {
                    'status': 'observed', 'strategyWinnerConfirmed': False,
                    'netProductReturnsVerified': False
                },
                'simulationRuntimeBrief': {
                    'status': 'observed', 'paper': {'accountsTotal': 11}
                },
                'entryBlockEvidence': {
                    'status': 'observed', 'accounts': [{'profile': 'paper-01',
                      'reasonCounts': [{'code': 'no-confirmed-plan', 'checks': 9}]}]
                }
            }
        }
        snapshot = copy.deepcopy(original)
        limited = diagnostics.bounded_report(original, 6800)
        areas = limited['areas']
        self.assertEqual(len(areas['simulationAndPush']['accounts']), 11)
        self.assertEqual(areas['simulationAndPush']['accounts'][0]['cash'], 1000.0)
        self.assertEqual(areas['simulationAndPush']['accounts'][0]['costsDebitedEur'], 3.2)
        self.assertFalse(areas['paperProfitEvidence']['strategyWinnerConfirmed'])
        self.assertEqual(areas['entryBlockEvidence']['accounts'][0]['reasonCounts'][0]['checks'], 9)
        self.assertIn('comparisonEvidence', limited['omittedAreas'])
        self.assertLessEqual(len(json.dumps(limited, ensure_ascii=False,
                                           separators=(',', ':')).encode('utf-8')), 6800)
        self.assertEqual(original, snapshot)

    def test_independent_paper_accounts_and_policy_survive_large_history(self):
        rows = [
            {'profile': 'model-%d' % i, 'initialEur': 1000,
             'closedModelBalanceEur': 985.0, 'modelProfitEur': -15.0,
             'entries': 2, 'exits': 1, 'wins': 0, 'losses': 1,
             'inconclusive': 1, 'positionOpen': False,
             'lastObservedAt': 1234, 'lastWait': 'minute-history-gap',
             'modelOnly': True, 'realOrders': False,
             'archivedEpochsRecent': ['H' * 12000]}
            for i in range(3)]
        independent = {'status': 'observed', 'checkedAt': 1234,
            'accountCount': 3, 'accounts': rows, 'realOrders': False,
            'productProfitVerified': False,
            'safetyPolicy': {'paperStopRiskBudgetPct': 1.0,
                             'modelRoundTripFixedCostEur': 2.0,
                             'maxHoldMinutes': 300, 'noOrders': True},
            'riskBudgetStudy': {'status': 'collecting', 'detail': 'R' * 8000}}
        source = {'focus': 'simulation', 'areas': {
            'independentIntradayPaper': independent,
            'riskStudyBrief': {'status': 'collecting', 'arms': []}}}
        original = copy.deepcopy(source)
        limited = diagnostics.bounded_report(source, 6800)
        projected = limited['areas']['independentIntradayPaper']
        self.assertEqual(projected['status'], 'observed')
        self.assertEqual(projected['checkedAt'], 1234)
        self.assertEqual(len(projected['accounts']), 3)
        self.assertEqual(projected['accounts'][0]['modelProfitEur'], -15.0)
        self.assertEqual(projected['accounts'][0]['lastWait'], 'minute-history-gap')
        self.assertEqual(projected['safetyPolicy']['paperStopRiskBudgetPct'], 1.0)
        self.assertEqual(projected['safetyPolicy']['maxHoldMinutes'], 300)
        self.assertFalse(projected['realOrders'])
        self.assertTrue(projected['truncated'])
        self.assertIn('riskBudgetStudy', projected['omittedSections'])
        self.assertIn('accounts.nonessential-details', projected['omittedSections'])
        self.assertNotIn('archivedEpochsRecent', projected['accounts'][0])
        self.assertLessEqual(len(json.dumps(limited, ensure_ascii=False,
                                           separators=(',', ':')).encode('utf-8')), 6800)
        self.assertEqual(source, original)
        self.assertEqual(diagnostics.bounded_report(source, 200000), source)

    def test_compact_simulation_preserves_original_minute_audit_without_inference(self):
        audit = {
            'status': 'invalid-original-1m', 'checkedAt': 1234,
            'validatorCode': 'minute-history-gap',
            'reasonCodes': {'missing-original-minutes': 2},
            'inspectedWindowMinutes': 120, 'distinctMinutes': 118,
            'missingOriginalMinutes': 2, 'checks': 30, 'failedChecks': 3,
            'lastFailureAt': 1234, 'lastSuccessfulAt': 1174,
            'readOnly': True, 'tradeRulesChanged': False,
            'originalDataReconstructed': False, 'brokerFillVerified': False,
            'productProfitVerified': False,
        }
        report = {'focus': 'simulation', 'areas': {
            'independentIntradayPaper': {
                'status': 'observed', 'accounts': [
                    {'profile': 'model-a', 'lastWait': 'minute-history-gap',
                     'archivedEpochsRecent': ['H' * 15000]}],
                'originalMinuteSourceAudit': dict(audit, rawHistory='X' * 5000),
            }}}
        original = copy.deepcopy(report)
        limited = diagnostics.bounded_report(report, 6800)
        projected = limited['areas']['independentIntradayPaper']
        self.assertTrue(projected['truncated'])
        self.assertEqual(projected['originalMinuteSourceAudit'], audit)
        self.assertNotIn('originalMinuteSourceAudit', projected['omittedSections'])
        self.assertEqual(report, original)
        self.assertLessEqual(len(json.dumps(limited, ensure_ascii=False,
                                           separators=(',', ':')).encode('utf-8')), 6800)
        independent = report['areas']['independentIntradayPaper']
        independent['originalMinuteSourceAudit'] = None
        self.assertIsNone(diagnostics.bounded_report(report, 6800)['areas'][
            'independentIntradayPaper']['originalMinuteSourceAudit'])
        del independent['originalMinuteSourceAudit']
        self.assertNotIn('originalMinuteSourceAudit',
                         diagnostics.bounded_report(report, 6800)['areas'][
                             'independentIntradayPaper'])

    def test_comparison_samples_keep_original_clocks_and_forward_metrics(self):
        case = {'status': 'inconclusive', 'startedAt': 1000, 'lastAt': 2000,
                'netReturnKnown': False, 'ledgerFeesEur': 2,
                'evidenceChain': {'sourceAt': 900, 'complete': False,
                                  'note': 'N' * 12000},
                'administrativeReview': {'status': 'pending',
                                         'resultVerified': False},
                'ledgerCostModel': {'feeEurPerOrder': 1}}
        comparison = {'status': 'partial', 'observedAt': '2026-11-27T12:00:00Z',
                      'realOrders': False, 'accountSamples': [
                          {'profile': 'paper-a', 'recentCases': {
                              'status': 'observed', 'scope': 'latest-five-not-complete-history',
                              'items': [case]},
                           'forwardValidationStatus': 'observed',
                           'forwardValidation': {'strategyWinnerConfirmed': False,
                               'validation': {'cases': 4, 'netEur': -8,
                                              'lastAt': 2100, 'profitFactor': 0.5}}},
                          {'profile': 'paper-b', 'recentCases': {
                              'status': 'unavailable', 'reason': 'read-failed'},
                           'forwardValidationStatus': 'unavailable',
                           'forwardValidation': None}]}
        source = {'focus': 'simulation', 'areas': {'comparisonEvidence': comparison}}
        original = copy.deepcopy(source)
        report = diagnostics.bounded_report(source, 6800)
        actual = report['areas']['comparisonEvidence']
        self.assertEqual(actual['status'], 'partial')
        self.assertEqual(actual['observedAt'], comparison['observedAt'])
        self.assertTrue(actual['truncated'])
        self.assertEqual(len(actual['accountSamples']), 2)
        account = actual['accountSamples'][0]
        row = account['recentCases']['items'][0]
        self.assertFalse(row['netReturnKnown'])
        self.assertEqual(row['evidenceChain']['sourceAt'], 900)
        self.assertEqual(row['lastAt'], 2000)
        self.assertFalse(row['administrativeReview']['resultVerified'])
        self.assertEqual(row['ledgerFeesEur'], 2)
        self.assertNotIn('note', row['evidenceChain'])
        self.assertEqual(account['forwardValidation'],
                         comparison['accountSamples'][0]['forwardValidation'])
        self.assertEqual(actual['accountSamples'][1], comparison['accountSamples'][1])
        self.assertEqual(source, original)
        self.assertLessEqual(len(json.dumps(report, ensure_ascii=False,
                                           separators=(',', ':')).encode('utf-8')), 6800)

    def test_entry_bucket_compaction_preserves_source_coverage_and_newest(self):
        windows = [{'startAt': 900000 * i, 'checks': i, 'reasonCodes': {'other': i}}
                   for i in range(16, 0, -1)]
        source = {'status': 'partial', 'accounts': [
            {'profile': 'paper-a', 'status': 'observed', 'totalChecks': 400,
             'reasonCounts': [{'reason': 'other', 'checks': 400}],
             'timeWindows15m': windows, 'timeWindowsStored': 22,
             'timeWindowsTruncated': False, 'timeWindowsFirstObservedAt': 900000,
             'latest': [{'reason': 'other', 'at': 1000}]},
            {'profile': 'paper-b', 'status': 'unavailable'}]}
        original = copy.deepcopy(source)
        result = diagnostics.compact_entry_windows(source)
        row = result['accounts'][0]
        self.assertEqual(row['timeWindows15m'], windows[:3])
        self.assertEqual(row['timeWindowsProjectionOmitted'], 13)
        self.assertEqual(row['timeWindowsStored'], 22)
        self.assertFalse(row['timeWindowsTruncated'])
        self.assertEqual(row['timeWindowsFirstObservedAt'], 900000)
        self.assertEqual(row['totalChecks'], 400)
        self.assertEqual(row['reasonCounts'], source['accounts'][0]['reasonCounts'])
        self.assertEqual(row['latest'], source['accounts'][0]['latest'])
        self.assertEqual(result['accounts'][1], source['accounts'][1])
        self.assertEqual(result['status'], 'partial')
        self.assertEqual(source, original)

    def test_comparison_summary_survives_without_evicting_other_observed_areas(self):
        cases = [{'status': 'inconclusive', 'startedAt': 5000 - i * 100,
                  'lastAt': 6000, 'netReturnKnown': False,
                  'evidenceChain': {'sourceAt': 4000, 'complete': False}}
                 for i in range(5)]
        accounts = [{'profile': 'paper-%02d' % i,
                     'recentCases': {'status': 'observed',
                                     'scope': 'latest-five-not-complete-history',
                                     'items': copy.deepcopy(cases)},
                     'forwardValidationStatus': 'observed',
                     'forwardValidation': {'validation': {'cases': 3, 'netEur': -2},
                                           'strategyWinnerConfirmed': False}}
                    for i in range(15)]
        accounts.append({'profile': 'unread', 'recentCases': {
            'status': 'unavailable', 'reason': 'bounded-read-failed'},
            'forwardValidationStatus': 'unavailable', 'forwardValidation': None})
        comparison = {'status': 'partial', 'observedAt': '2026-11-27T12:00:00Z',
                      'accountSamples': accounts, 'readOnly': True, 'realOrders': False,
                      'gapEvidence': {'historicalReview': {'status': 'partial',
                          'counts': {'sourceOnlyAfter': 1},
                          'originalTradeReplayVerified': False,
                          'items': [{'recordedAt': 5000, 'detail': 'X' * 20000}]}}}
        source = {'focus': 'simulation', 'areas': {
            'comparisonEvidence': comparison,
            'newStudiesBrief': {'status': 'observed', 'detail': 'N' * 1200},
            'simulationRuntimeBrief': {'status': 'observed', 'paper': {'accountsTotal': 15}}}}
        original = copy.deepcopy(source)
        fallback = diagnostics.comparison_summary_fallback(comparison)
        self.assertIsNotNone(fallback)
        # Size the budget to fit the brief but not the full comparison.
        budget = len(json.dumps(fallback, ensure_ascii=False,
                                separators=(',', ':')).encode('utf-8')) + 3500
        report = diagnostics.bounded_report(source, budget)
        projected = report['areas']['comparisonEvidence']
        self.assertEqual(projected['status'], 'partial')
        self.assertEqual(projected['sourceStatus'], 'partial')
        self.assertEqual(projected['observedAt'], comparison['observedAt'])
        self.assertEqual(len(projected['accountSamples']), 16)
        first = projected['accountSamples'][0]
        self.assertEqual(first['recentCases']['status'], 'unavailable')
        self.assertNotIn('items', first['recentCases'])
        self.assertEqual(first['caseSampleSummary']['sampleSize'], 5)
        self.assertEqual(first['caseSampleSummary']['statusCounts'], {'inconclusive': 5})
        self.assertEqual(first['caseSampleSummary']['productReturnKnownCounts']['unknown'], 5)
        self.assertEqual(first['caseSampleSummary']['firstSampleClocks']['sourceAt'], 4000)
        self.assertEqual(first['forwardValidation'], accounts[0]['forwardValidation'])
        self.assertNotIn('caseSampleSummary', projected['accountSamples'][-1])
        self.assertEqual(projected['accountSamples'][-1]['recentCases']['reason'],
                         'bounded-read-failed')
        self.assertFalse(projected['gapEvidence']['historicalReview']['originalTradeReplayVerified'])
        self.assertEqual(report['areas']['newStudiesBrief'], source['areas']['newStudiesBrief'])
        self.assertEqual(report['areas']['simulationRuntimeBrief'],
                         source['areas']['simulationRuntimeBrief'])
        self.assertNotIn('comparisonEvidence', report['omittedAreas'])
        aggregate = next(item for item in report['summary']['attention']
                         if item.get('meaning') ==
                         'bounded-original-comparison-findings-aggregated')
        self.assertEqual(aggregate['severity'], 'warning')
        self.assertGreater(aggregate['sampledFindingCounts']['inconclusive'], 0)
        self.assertFalse(aggregate['fullFindingCoverageVerified'])
        self.assertEqual(report['summary']['assessment'], 'needs-attention')
        self.assertEqual(source, original)
        self.assertLessEqual(len(json.dumps(report, ensure_ascii=False,
                                           separators=(',', ':')).encode('utf-8')), budget)
        tiny = diagnostics.bounded_report(source, 1500)
        self.assertEqual(tiny['areas']['comparisonEvidence']['reason'],
                         'omitted-response-size-limit')
        self.assertIn('comparisonEvidence', tiny['omittedAreas'])

    def test_comparison_restored_by_compacting_duplicate_block_details(self):
        # Production-shaped 15-profile response with five ordered block
        # records per profile and aggregate counts kept independently.
        blocks = {'status': 'observed', 'accounts': []}
        samples = []
        for i in range(15):
            profile = 'paper-%02d' % i
            records = [{'reason': str(j) + 'R' * 400, 'at': j + 1,
                        'lastAt': j + 2, 'sourceAt': j + 1, 'checks': 2}
                       for j in range(5)]
            blocks['accounts'].append({
                'profile': profile, 'status': 'observed', 'totalChecks': 90,
                'reasonCounts': [{'reason': 'no-plan', 'checks': 90}],
                'storedRecords': 45, 'returnedRecords': 5, 'omittedRecords': 40,
                'sourceTruncated': False, 'latest': records,
                'timeWindows15m': [{'startAt': 10, 'checks': 90}]})
            samples.append({'profile': profile,
                'recentCases': {'status': 'observed', 'items': [
                    {'status': 'closed', 'startedAt': 100, 'netReturnKnown': True}]},
                'forwardValidationStatus': 'observed',
                'forwardValidation': {'validation': {'cases': 1, 'netEur': -2}}})
        comparison = {'status': 'observed', 'accountSamples': samples,
                      'gapEvidence': {'historicalReview': {'status': 'partial',
                          'items': [{'detail': 'X' * 100000}]}}}
        source = {'focus': 'simulation', 'areas': {
            'entryBlockEvidence': blocks, 'comparisonEvidence': comparison,
            'newStudiesBrief': {'status': 'observed', 'detail': 'N' * 500},
            'simulationRuntimeBrief': {'status': 'observed'}}}
        original = copy.deepcopy(source)
        def size(obj):
            return len(json.dumps(obj, ensure_ascii=False,
                                  separators=(',', ':')).encode('utf-8'))
        omitted = dict(source, status='partial', truncated=True,
                       omittedAreas=['comparisonEvidence'],
                       summary=diagnostics.summary(source['areas']),
                       areas=dict(source['areas'], comparisonEvidence={
                           'status': 'unavailable', 'reason': 'omitted-response-size-limit'}))
        budget = size(omitted) + 100
        report = diagnostics.bounded_report(source, budget)
        self.assertEqual(report['areas']['comparisonEvidence']['status'], 'partial')
        self.assertEqual(len(report['areas']['comparisonEvidence']['accountSamples']), 15)
        for old, new in zip(blocks['accounts'],
                            report['areas']['entryBlockEvidence']['accounts']):
            self.assertEqual(new['latest'], old['latest'][-1:])
            self.assertEqual(new['returnedRecords'], 1)
            self.assertEqual(new['omittedRecords'], 44)
            self.assertEqual(new['latestProjectionOmitted'], 4)
            self.assertEqual(new['storedRecords'], old['storedRecords'])
            self.assertEqual(new['reasonCounts'], old['reasonCounts'])
            self.assertEqual(new['totalChecks'], old['totalChecks'])
            self.assertEqual(new['sourceTruncated'], old['sourceTruncated'])
            self.assertEqual(new['timeWindows15m'], old['timeWindows15m'])
        self.assertEqual(report['areas']['newStudiesBrief'], source['areas']['newStudiesBrief'])
        self.assertEqual(report['areas']['simulationRuntimeBrief'],
                         source['areas']['simulationRuntimeBrief'])
        self.assertNotIn('comparisonEvidence', report['omittedAreas'])
        self.assertLessEqual(size(report), budget)
        self.assertEqual(source, original)
        self.assertIs(diagnostics.compact_entry_latest({'accounts': [
            {'latest': [{}, {}], 'storedRecords': 1}]}).get('truncated'), None)

    def test_truly_tiny_budget_is_not_claimed_as_complete(self):
        original = {'areas': {'simulationAndPush': {
            'status': 'observed', 'accounts': [
                {'profile': str(i), 'cash': 100, 'equity': 100} for i in range(40)]}}}
        limited = diagnostics.bounded_report(original, 650)
        self.assertTrue(limited['truncated'])
        self.assertIn('simulationAndPush', limited['omittedAreas'])
        self.assertEqual(limited['areas']['simulationAndPush']['status'], 'unavailable')
        self.assertEqual(limited['areas']['simulationAndPush']['reason'],
                         'omitted-response-size-limit')


if __name__ == '__main__':
    unittest.main()
