"""The private KO report must distinguish prospective proof checks from legacy cycles."""
import copy
import json
import unittest

import bob_diagnostics as d


class KoEntryDiagnosticsProjectionTests(unittest.TestCase):
    def sample(self):
        return dict(version=1,startedAt=1795900000000,evaluations=3,
            candidateRows=7,proofChecks=7,proofAccepted=2,eligibleBands=1,
            stageCounts={'analysis-not-ready':2,'verified-issuer-pair':1},
            last=dict(checkedAt=1795900060000,dataAt=1795900050000,
                stage='verified-issuer-pair',candidateRows=7,proofChecks=7,
                proofAccepted=2,eligibleBands=1))

    def test_distance_separates_old_and_new_counters(self):
        raw=dict(status='collecting',arms=[],originalQuoteChecks=26580,
                 eligiblePricePairs=0,entryDiagnostics=self.sample())
        snapshot=copy.deepcopy(raw)
        brief=d.ko_distance_brief(raw)
        self.assertEqual(brief['originalQuoteChecks'],26580)
        self.assertEqual(brief['eligiblePricePairsMeaning'],'virtual-entries-not-all-eligible-candidates')
        self.assertEqual(brief['entryDiagnostics']['proofChecks'],7)
        self.assertEqual(brief['entryDiagnostics']['last']['dataAt'],1795900050000)
        self.assertEqual(brief['entryDiagnostics']['startedAt'],1795900000000)
        self.assertEqual(raw,snapshot)
        self.assertFalse(brief['realOrders'])

    def test_old_states_are_not_observed_not_zero(self):
        self.assertEqual(d.ko_distance_brief({'status':'collecting','arms':[]})['entryDiagnostics'],
                         {'status':'not-observed'})
        brief=d.ko_leverage_brief({'status':'collecting','entryDiagnostics':{'balanced':self.sample()}})
        self.assertEqual(brief['entryDiagnostics']['balanced']['proofAccepted'],2)
        self.assertEqual(brief['entryDiagnostics']['high-safe'],{'status':'not-observed'})
        self.assertFalse(brief['strategyWinnerConfirmed'])

    def test_projection_is_bounded_and_rejects_unknown_keys_and_invalid_values(self):
        raw=self.sample()
        raw.update(proofChecks=True,proofAccepted=-1,startedAt=float('inf'),secret='do not expose')
        raw['stageCounts']['untrusted-stage']='X'*100000
        raw['last'].update(stage=['untrusted'],dataAt=float('nan'),isin='PRIVATE')
        brief=d.ko_entry_diagnostics_brief(raw)
        self.assertIsNone(brief['proofChecks'])
        self.assertIsNone(brief['proofAccepted'])
        self.assertIsNone(brief['startedAt'])
        self.assertIsNone(brief['last']['dataAt'])
        self.assertIsNone(brief['last']['stage'])
        encoded=json.dumps(brief,allow_nan=False)
        self.assertNotIn('PRIVATE',encoded)
        self.assertNotIn('untrusted',encoded)
        self.assertNotIn('secret',encoded)
        self.assertLess(len(encoded),1500)


if __name__ == '__main__':
    unittest.main()
