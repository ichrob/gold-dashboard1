import hashlib
import json
from pathlib import Path
import sqlite3
import tempfile
import unittest

from cloudflare_d1_candle_restore import restore


class ObservationRestoreTests(unittest.TestCase):
    def setUp(self):
        self.pages = {}
        self.tip = None
        self.after = [120000, '', 0, '']
        self.raw = []
        for seen in (120000, 120001):
            key = 'biquote/1m' if seen == 120000 else 'xaus/1m'
            label = 'biquote · XAU/USD Broker/MT5' if seen == 120000 else 'XAUS · datierte XAU/USD-Historie'
            raw = json.dumps(dict(source=label,instrument='XAU/USD',openTime=60000,isOpen=False,
                                  providerIsOpen=False,open=2,high=2,low=2,close=2)).replace('"close": 2','"close": 2.000')
            self.raw.append(raw)
            digest = hashlib.sha256(raw.encode()).hexdigest()
            row = dict(source_key=key, open_time=60000, digest=digest, payload=raw, d1_first_seen_ms=seen)
            page = dict(version=1, provenance='d1-first-seen', start=120000, previous=self.tip,
                        after=self.after, rows=[row])
            data = json.dumps(page,separators=(',', ':')).encode()
            self.tip = hashlib.sha256(data).hexdigest()
            self.pages[self.tip] = data
            self.after = [seen,key,60000,digest]
        self.pages['head'] = json.dumps(dict(version=1,start=120000,tip=self.tip,after=self.after))

    def test_archive_only_restore_checks_raw_identity_and_never_overwrites(self):
        with tempfile.TemporaryDirectory() as tmp:
            output = Path(tmp, 'results.sqlite')
            del self.pages['head']  # Recovery of an independently pinned tip.
            result = restore(output, self.pages.__getitem__, pinned_tip=self.tip)
            self.assertEqual((result['rows'], result['pages']), (2,2))
            conn = sqlite3.connect(output)
            try:
                self.assertEqual(conn.execute('SELECT payload FROM observations ORDER BY source_key').fetchall(), [(s,) for s in self.raw])
                self.assertEqual(conn.execute('SELECT tip FROM receipt').fetchone()[0], self.tip)
            finally:
                conn.close()
            with self.assertRaises(FileExistsError):
                restore(output,self.pages.__getitem__)

    def test_missing_or_tampered_pages_leave_no_partial_output(self):
        previous = json.loads(self.pages[self.tip])['previous']
        with tempfile.TemporaryDirectory() as tmp:
            output = Path(tmp, 'results.sqlite')
            for invalid in (b'{}', None):
                if invalid is not None:
                    self.pages[previous] = invalid
                else:
                    del self.pages[previous]
                with self.assertRaises((ValueError,KeyError)):
                    restore(output,self.pages.__getitem__)
                self.assertFalse(output.exists())
