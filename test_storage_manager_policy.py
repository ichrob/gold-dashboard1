import unittest
from storage_manager_policy import assess

NOW = 1796241000


def sample(used=60, limit=100, unit='bytes', at=NOW, verified=True):
    return dict(used=used, limit=limit, unit=unit, observedAt=at, verified=verified)


class StorageManagerPolicyTests(unittest.TestCase):
    def test_missing_inputs_never_green(self):
        result = assess({}, now=NOW)
        self.assertTrue(all(r['status'] == 'unverified' for r in result['resources'].values()))
        self.assertFalse(result['mutationAuthorized'])
        self.assertFalse(result['deletionAuthorized'])
        self.assertFalse(result['paidFallbackAllowed'])
        self.assertIsNone(result['physicalBytesFreed'])

    def test_distinct_resource_thresholds(self):
        result = assess({'render_pg_ram': sample(75), 'render_disk': sample(60),
                         'd1_rows_written': sample(60, unit='rows/utc-day')}, now=NOW)['resources']
        self.assertEqual(result['render_pg_ram']['status'], 'above-target')
        self.assertEqual(result['render_disk']['status'], 'within-target')
        self.assertEqual(result['d1_rows_written']['status'], 'critical')
        self.assertEqual(result['aiven_pg_ram']['status'], 'unverified')

    def test_stale_future_wrong_units_and_bool_rejected(self):
        for bad in (sample(at=NOW-301), sample(at=NOW+1), sample(unit='rows/utc-day'),
                    sample(used=True), sample(limit=0), sample(verified=False)):
            with self.subTest(bad=bad):
                result = assess({'drive_disk':bad}, now=NOW)['resources']['drive_disk']
                self.assertIsNone(result['usedPct'])
                self.assertIsNone(result['withinTarget'])

    def test_quota_midnight_reset_not_assumed(self):
        midnight = 1800000000//86400*86400
        result = assess({'d1_rows_written':sample(unit='rows/utc-day', at=midnight-1)},
                        now=midnight)['resources']['d1_rows_written']
        self.assertEqual(result['status'], 'wrong-quota-period')

    def test_thresholds_not_rounded_before_comparison(self):
        for used, expected in ((60000, 'within-target'), (60001, 'above-target'),
                               (79999, 'above-target'), (80000, 'critical'),
                               (110000, 'critical')):
            with self.subTest(used=used):
                result = assess({'render_pg_ram':sample(used,100000)}, now=NOW)['resources']
                self.assertEqual(result['render_pg_ram']['status'], expected)

    def test_unknown_resource_and_secret_fields_not_echoed(self):
        result = assess({'render_disk':dict(sample(), token='not-for-output'),
                         'other':sample()}, now=NOW)
        self.assertNotIn('other', result['resources'])
        self.assertNotIn('not-for-output', repr(result))


if __name__ == '__main__':
    unittest.main()
