import io
import hashlib
import os
import tempfile
import unittest
import zipfile
from dataclasses import replace
from unittest.mock import patch
import aurum_cfd_archive as a

HEADER = ','.join(a.HEADER) + '\n'
ROWS = [
    '2021-12-31 23:59:00,1,1,1,1,1,0,0',
    '2022-01-01 00:00:00,1800,1802,1799,1801,10,1,0',
    '2022-12-31 23:59:00,1810,1812,1809,1811,10,1,0',
    '2025-01-01 00:00:00,not-read,not-read,not-read,not-read,0,0,0',
]

class BridgeTest(unittest.TestCase):
    def fixture(self, rows=ROWS, header=HEADER, duplicate_member=False):
        f = tempfile.TemporaryFile()
        self.addCleanup(f.close)
        with zipfile.ZipFile(f, 'w', compression=zipfile.ZIP_DEFLATED) as z:
            z.writestr('data/xauusd_m1.csv', header+'\n'.join(rows)+'\n')
            if duplicate_member:
                z.writestr('other/xauusd_m1.csv', header)
        f.seek(0)
        data=f.read()
        f.seek(0)
        return f, a.Manifest(hashlib.sha256(data).hexdigest(), len(data), len(rows), rows[0][:19], rows[-1][:19])

    def scan(self, rows=ROWS, **kw):
        f,m=self.fixture(rows,**kw)
        out=[]
        p=a.stream_sample(f,out.append,m)
        return p,out

    def test_scope(self):
        p,out=self.scan()
        self.assertEqual((p['archiveRows'],p['sampleRows']), (4,2))
        self.assertFalse(p['holdoutScored'])
        self.assertEqual(out[0]['openTime'],1640995200000)
        self.assertEqual(out[1]['openTime'],1672531140000)
        self.assertFalse(any('availableAt' in r or 'recordedAt' in r for r in out))
        self.assertEqual({r['source'] for r in out},{a.SOURCE})

    def test_bad_hash_no_emission(self):
        f,m=self.fixture(); out=[]
        with self.assertRaisesRegex(ValueError,'hash mismatch'):
            a.stream_sample(f,out.append,replace(m,sha256='0'*64))
        self.assertEqual(out,[])

    def test_bad_size(self):
        f,m=self.fixture()
        with self.assertRaisesRegex(ValueError,'hash mismatch'):
            a.stream_sample(f,lambda _:None,replace(m,size=m.size+1))

    def test_duplicate_time(self):
        with self.assertRaisesRegex(ValueError,'duplicate'):
            self.scan([ROWS[0],ROWS[1],ROWS[1],ROWS[-1]])

    def test_bad_ohlc(self):
        with self.assertRaisesRegex(ValueError,'OHLC'):
            self.scan([ROWS[0],ROWS[1].replace('1802','1798'),ROWS[-1]])

    def test_bad_header(self):
        with self.assertRaisesRegex(ValueError,'header'):
            self.scan(header='wrong\n')

    def test_duplicate_member(self):
        with self.assertRaisesRegex(ValueError,'one M1'):
            self.scan(duplicate_member=True)

    def test_count_mismatch(self):
        f,m=self.fixture()
        with self.assertRaisesRegex(ValueError,'manifest'):
            a.stream_sample(f,lambda _:None,replace(m,rows=m.rows+1))

    def test_no_sample(self):
        with self.assertRaisesRegex(ValueError,'sample mismatch'):
            self.scan([ROWS[0],ROWS[-1]])

    def test_render_guard(self):
        with patch.dict(os.environ,{'RENDER':'true'}):
            with self.assertRaisesRegex(ValueError,'external executor'):
                a.guard()

    def test_regularized_scope_excludes_holdout(self):
        rows = ROWS[:3] + [
            '2023-01-01 00:00:00,1810,1812,1809,1811,10,1,0',
            '2024-12-31 23:59:00,2600,2602,2599,2601,10,1,0',
            ROWS[-1],
        ]
        f,m=self.fixture(rows); out=[]
        proof=a.stream_sample(f,out.append,m,regularized=True)
        self.assertEqual(proof['sampleEndExclusive'],'2025-01-01 00:00:00')
        self.assertEqual(proof['sampleRows'],4)
        self.assertEqual(out[-1]['openTime'],1735689540000)
        self.assertFalse(proof['holdoutScored'])
        self.assertFalse(any('availableAt' in r or 'recordedAt' in r for r in out))

    def test_research_modes_mutually_exclusive(self):
        with self.assertRaisesRegex(ValueError,'mutually exclusive'):
            a.run('never-opened.zip',diagnostics=True,regularized=True)

if __name__=='__main__':
    unittest.main()
