import gzip
import json
import unittest
from unittest.mock import patch
import final_hour_inventory as inventory

class FinalHourInventoryTest(unittest.TestCase):
    def setUp(self):
        key = 'biquote/1h'
        self.clock = 3600000
        self.cut = self.clock * 4
        self.entry = dict(key=key, manifest='b'*64, clockProof='c'*64, sourceSha256='d'*64,
                          clocks=1, count=2)
        cut = '1970-01-01T04:00:00.000001+00:00'
        self.catalog = dict(version=1, kind='verified-postgresql-h1-revisions-and-clock-proof',
                            cut=cut, series=[self.entry, {**self.entry, 'key':'xaus/1h'}])
        self.proof = dict(version=1, cut=cut, key=key, manifest='b'*64, sourceSha256='d'*64,
                          allVisibleClocks={str(self.clock): dict(count=2, sha256='e'*64)})
        inventory._inventory.cache_clear()
        self.addCleanup(inventory._inventory.cache_clear)
        def read(kind, digest):
            return (json.dumps(self.catalog).encode() if kind=='snapshots' else
                    gzip.compress(json.dumps(self.proof).encode()))
        self.patch = patch.object(inventory,'exchange',side_effect=read)
        self.patch.start()
        self.addCleanup(self.patch.stop)

    def coverage(self, drain):
        return inventory.final_coverage('a'*64,'biquote/1h',[self.clock,2*self.clock],
                                        drain, self.cut*2,'b'*64)

    def test_reads_absence_and_multiple_revisions_after_frozen_cut(self):
        c = self.coverage(self.cut)
        self.assertEqual(c['asOfMs'],self.cut+1)
        self.assertEqual(c['clocks'][str(self.clock)]['count'],2)
        self.assertEqual(c['clocks'][str(2*self.clock)]['count'],0)

    def test_rejects_predrain_or_incomplete_inventory(self):
        with self.assertRaises(ValueError):
            self.coverage(self.cut+1)
        inventory._inventory.cache_clear()
        self.proof['allVisibleClocks'].clear()
        with self.assertRaises(ValueError):
            self.coverage(self.cut)
