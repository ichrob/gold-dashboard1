import gzip
import hashlib
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from bob_long_history_audit import audit


class HistoryAuditTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.a = Path(self.tmp.name) / 'candles.gz'
        self.b = Path(self.tmp.name) / 'calendar.gz'
        self.rows = [dict(openTime=t, instrument='XAU/USD', source='synthetic-test', isOpen=False,
                          open=100., high=102., low=99., close=101.) for t in (0, 60000, 180000)]
        self.calendar = [0, 60000, 180000]

    def inputs(self):
        for p, values in ((self.a, self.rows), (self.b, self.calendar)):
            p.write_bytes(gzip.compress(b''.join(json.dumps(v).encode()+b'\n' for v in values), mtime=0))
        return dict(candles=self.a, calendar=self.b, candle_sha=hashlib.sha256(self.a.read_bytes()).hexdigest(),
                    calendar_sha=hashlib.sha256(self.b.read_bytes()).hexdigest(), source='synthetic-test', start=0, end=240000)

    def test_valid_and_declared_gap(self):
        r = audit(**self.inputs())
        self.assertEqual(r['bars'], 3)
        self.assertFalse(r['fullHistoryAccepted'])
        self.assertFalse(r['rightsVerified'])

    def test_missing(self):
        self.rows.pop(1)
        with self.assertRaises(ValueError): audit(**self.inputs())

    def test_duplicate_in_both_inputs(self):
        self.rows[1]['openTime'] = self.calendar[1] = 0
        with self.assertRaises(ValueError): audit(**self.inputs())

    def test_source(self):
        self.rows[1]['source'] = 'other'
        with self.assertRaises(ValueError): audit(**self.inputs())

    def test_unclosed(self):
        self.rows[1]['isOpen'] = True
        with self.assertRaises(ValueError): audit(**self.inputs())

    def test_bad_ohlc(self):
        self.rows[1]['high'] = 90
        with self.assertRaises(ValueError): audit(**self.inputs())

    def test_hash(self):
        args = self.inputs()
        args['calendar_sha'] = '0'*64
        with self.assertRaises(ValueError): audit(**args)

    def test_render(self):
        with patch.dict(os.environ, {'RENDER':'true'}):
            with self.assertRaisesRegex(ValueError, 'external executor'): audit(**self.inputs())

    def test_cutoff(self):
        args = self.inputs()
        args['end'] = 180000
        with self.assertRaises(ValueError): audit(**args)

if __name__ == '__main__':
    unittest.main()
