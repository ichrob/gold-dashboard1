import unittest
from storage_manager_policy import assess, recommend, plan_batch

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


class StorageRouteTests(unittest.TestCase):
    def setUp(self):
        self.data = dict({'class':'closed-original'}, closed=True,
                         activeDependency=False, sourceRetained=True,
                         peakBytes={'b2_disk':10, 'drive_disk':10})
        self.resources = {'b2_disk':sample(50), 'drive_disk':sample(50)}
        self.proofs = {provider:dict(verified=True, freeTierConfirmed=True,
                       allOperationAndTransferBudgetsConfirmed=True,
                       readerCompatible=True, observedAt=NOW,
                       peakBytes={key:10}, **{'class':'closed-original'})
                       for provider,key in (('b2','b2_disk'),('drive','drive_disk'))}

    def plan(self):
        return recommend(self.data, self.resources, self.proofs, now=NOW)

    def test_archive_preference_and_no_mutation(self):
        result = self.plan()
        self.assertEqual(result['candidate'], 'b2')
        self.assertEqual(result['status'], 'candidate-for-review')
        self.assertFalse(result['mutationAuthorized'])
        self.assertFalse(result['deletionAuthorized'])
        self.assertFalse(result['paidFallbackAllowed'])
        self.assertIsNone(result['physicalBytesFreed'])

    def test_peak_reserve_fallback_and_no_render_fallback(self):
        self.resources['b2_disk'] = sample(61)
        self.assertEqual(self.plan()['candidate'], 'drive')
        self.resources['drive_disk'] = sample(61)
        self.resources['render_disk'] = sample(1)
        self.assertIsNone(self.plan()['candidate'])
        self.assertEqual(self.plan()['blocked']['b2'], 'insufficient-peak-reserve')

    def test_unknown_or_active_data_protected(self):
        for change in ({'class':'live-signal'}, {'closed':False},
                       {'activeDependency':True}, {'sourceRetained':False}):
            with self.subTest(change=change):
                result = recommend(dict(self.data, **change), self.resources, self.proofs, now=NOW)
                self.assertEqual(result['status'], 'protected')
                self.assertIsNone(result['candidate'])

    def test_requires_current_bound_budget_and_reader_proofs(self):
        self.proofs.pop('drive')
        for change in ({'observedAt':NOW-301}, {'freeTierConfirmed':False},
                       {'allOperationAndTransferBudgetsConfirmed':False},
                       {'readerCompatible':False}, {'peakBytes':{'b2_disk':9}},
                       {'class':'closed-journal'}):
            with self.subTest(change=change):
                result = recommend(self.data, self.resources,
                    {'b2':dict(self.proofs['b2'], **change)}, now=NOW)
                self.assertIsNone(result['candidate'])

    def test_aiven_requires_ram_and_disk_peak(self):
        data = dict(self.data, **{'class':'closed-historical-computation',
                    'peakBytes':{'aiven_disk':10,'aiven_pg_ram':10}})
        proof = dict(self.proofs['b2'], **{'class':data['class'], 'peakBytes':data['peakBytes']})
        resources = {'aiven_disk':sample(40)}
        self.assertIsNone(recommend(data, resources, {'aiven':proof}, now=NOW)['candidate'])
        resources['aiven_pg_ram'] = sample(61)
        self.assertIsNone(recommend(data, resources, {'aiven':proof}, now=NOW)['candidate'])
        resources['aiven_pg_ram'] = sample(60)
        self.assertEqual(recommend(data, resources, {'aiven':proof}, now=NOW)['candidate'],'aiven')

    def test_stale_capacity_and_bad_peak_fail_closed(self):
        self.resources['b2_disk'] = sample(at=NOW-301)
        self.proofs.pop('drive')
        self.assertIsNone(self.plan()['candidate'])
        self.resources['b2_disk'] = sample(40)
        self.data['peakBytes']['b2_disk'] = True
        self.assertIsNone(self.plan()['candidate'])


class StorageBatchTests(unittest.TestCase):
    def setUp(self):
        self.resources = {'b2_disk':sample(50), 'drive_disk':sample(50)}
        self.snapshot = dict(verified=True, complete=True, observedAt=NOW, reservations=[])

    def job(self, key, version='a'*64):
        data = dict({'class':'closed-original'}, closed=True, activeDependency=False,
                    sourceRetained=True, peakBytes={'b2_disk':15,'drive_disk':15})
        evidence = {p:dict(verified=True, freeTierConfirmed=True,
                    allOperationAndTransferBudgetsConfirmed=True, readerCompatible=True,
                    observedAt=NOW, jobId=key, dataVersion=version,
                    peakBytes={p+'_disk':15}, **{'class':'closed-original'})
                    for p in ('b2','drive')}
        return dict(jobId=key, dataVersion=version, data=data, evidence=evidence)

    def plan(self, jobs):
        return plan_batch(jobs,self.resources,self.snapshot,now=NOW)

    def test_batch_does_not_overbook_or_mutate_input(self):
        result = self.plan([self.job('one'),self.job('two'),self.job('three')])
        self.assertEqual([p['candidate'] for p in result['plans']], ['b2','drive',None])
        self.assertEqual(self.resources['b2_disk']['used'],50)
        self.assertFalse(result['atomicReservationCreated'])
        self.assertFalse(result['aggregateTransferBudgetVerified'])
        self.assertFalse(result['mutationAuthorized'])

    def test_duplicate_job_and_existing_reservation_counted_once(self):
        self.snapshot['reservations'] = [dict(jobId='existing',dataVersion='a'*64,
                                        provider='b2',peakBytes={'b2_disk':15})]
        result = self.plan([self.job('existing'),self.job('one'),self.job('one')])
        self.assertEqual([p['candidate'] for p in result['plans']], [None,'drive',None])
        self.assertEqual(result['plans'][0]['status'],'already-planned-or-reserved')
        self.assertEqual(result['plans'][2]['status'],'already-planned-or-reserved')

    def test_conflicting_versions_block_entire_batch(self):
        result = self.plan([self.job('one'),self.job('one','b'*64)])
        self.assertEqual(result['status'],'job-version-conflict')
        self.assertEqual(result['plans'],[])

    def test_stale_or_incomplete_snapshot_blocks_batch(self):
        for change in ({'observedAt':NOW-301},{'complete':False},
                       {'reservations':[dict(jobId='x',dataVersion='a'*64,
                                  provider='b2',peakBytes={'b2_disk':True})]}):
            with self.subTest(change=change):
                result=plan_batch([self.job('one')],self.resources,
                                  dict(self.snapshot,**change),now=NOW)
                self.assertEqual(result['status'],'reservation-inventory-unverified')
                self.assertEqual(result['plans'],[])

    def test_proof_bound_to_specific_job_version(self):
        job = self.job('one')
        job['evidence']['b2']['dataVersion']='b'*64
        job['evidence']['drive']['jobId']='other'
        self.assertIsNone(self.plan([job])['plans'][0]['candidate'])

    def test_reservation_duplicate_blocks_inventory(self):
        reservation=dict(jobId='x',dataVersion='a'*64,provider='b2',
                         peakBytes={'b2_disk':15})
        self.snapshot['reservations']=[reservation,reservation]
        self.assertEqual(self.plan([self.job('one')])['status'],
                         'reservation-inventory-unverified')


    def test_negative_usage_cannot_be_repaired_by_reservation(self):
        self.resources['b2_disk'] = sample(-5)
        self.resources.pop('drive_disk')
        self.snapshot['reservations'] = [dict(jobId='existing', dataVersion='a'*64,
                                             provider='b2', peakBytes={'b2_disk':15})]
        self.assertIsNone(self.plan([self.job('new')])['plans'][0]['candidate'])


class StorageSnapshotAdapterTests(unittest.TestCase):
    def snapshot(self):
        from render_disk_metrics import RESOURCE
        from storage_capacity import ALLOCATION_BYTES
        return dict(observedAt=NOW, configuredAllocationBytes=ALLOCATION_BYTES,
                    databaseBytes=123, archiveWorker={'driveQuotaAvailable': 123},
                    renderVolume=dict(status='observed', source='render-metrics-api',
                                      resource=RESOURCE, scope='volume-usage', unit='bytes',
                                      diskUsage=1_900_000_000, observedAt=NOW-60))

    def test_only_current_bound_provider_volume_is_observed(self):
        from storage_manager_policy import compact_storage_status
        result = compact_storage_status(self.snapshot())
        self.assertEqual(result['renderDiskUsedPct'], 38.0)
        self.assertEqual(result['renderDiskObservedAt'], NOW-60)
        self.assertEqual(result['observedResources'], 1)
        self.assertFalse(result['mutationAuthorized'])
        self.assertFalse(result['deletionAuthorized'])

    def test_cached_samples_count_only_with_their_original_fresh_timestamp(self):
        from storage_manager_policy import compact_storage_status
        snap = self.snapshot()
        snap['renderMemorySample'] = dict(verified=True, used=6, limit=10,
                                          observedAt=NOW-299, unit='bytes')
        snap['archiveDriveQuotaSample'] = dict(verified=True, used=4, limit=10,
                                               observedAt=NOW-300, unit='bytes')
        result = compact_storage_status(snap)
        self.assertEqual((result['observedResources'], result['renderRamUsedPct'],
                          result['driveDiskUsedPct']), (3, 60, 40))
        snap['observedAt'] += 2
        stale = compact_storage_status(snap)
        self.assertEqual(stale['observedResources'], 1)
        self.assertNotIn('driveDiskUsedPct', stale)
        self.assertNotIn('renderRamUsedPct', stale)

    def test_wrong_resource_stale_and_logical_size_do_not_substitute(self):
        from storage_manager_policy import compact_storage_status
        for change in ({'resource':'other'}, {'source':'unknown'}, {'observedAt':NOW-301},
                       {'observedAt':NOW+1}, {'unit':'GB'}, {'diskUsage':True}):
            with self.subTest(change=change):
                snapshot = self.snapshot()
                snapshot['renderVolume'].update(change)
                result = compact_storage_status(snapshot)
                self.assertEqual(result['observedResources'], 0)
                self.assertIsNone(result['renderDiskObservedAt'])
                self.assertIsNone(result['renderDiskUsedPct'])


if __name__ == '__main__':
    unittest.main()
