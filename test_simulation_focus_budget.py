"""Keep bounded simulation account evidence ahead of optional research history."""
import copy
import json
import unittest

import bob_diagnostics as diagnostics


class FocusedSimulationBudgetTests(unittest.TestCase):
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
