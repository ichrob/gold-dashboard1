import sqlite3
import subprocess
import tempfile
import unittest
from pathlib import Path
from urllib.error import HTTPError, URLError

import paper_classic_diagnostics as diag


class ClassicDiagnosticTest(unittest.TestCase):
    def test_status_not_trade(self):
        for status, code in [('booked','observation-committed'),('duplicate','duplicate'),('outside-session','outside-session'),('other','unknown-result')]:
            self.assertEqual(diag.result_code({'status':status}),code)

    def test_fixed_codes_only(self):
        for exc, code in [(PermissionError('private'), 'permission-denied'),
                          (HTTPError('https://example.invalid',403,'',{},None),'permission-denied'),
                          (TimeoutError('private'),'source-timeout'),
                          (URLError(TimeoutError()),'source-timeout'),
                          (subprocess.TimeoutExpired(['private'],1),'evaluator-failed'),
                          (ValueError('both spot sources unavailable'),'spot-unavailable'),
                          (ValueError('original rule not verified'),'policy-invalid'),
                          (ValueError('incomplete 5m candles'),'candle-unavailable'),
                          (RuntimeError('wrong registered ledger'),'ledger-invalid'),
                          (ValueError('inputs expired before commit'),'input-expired'),
                          (ValueError('arbitrary private text'),'unexpected-error')]:
            self.assertEqual(diag.error_code(exc),code)

    def test_first_attempt_and_no_ledger_changes(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)
            ledger=root/'ledger.sqlite3'; ledger.write_bytes(b'synthetic ledger')
            t=1796634000000
            diag.record(root,t,t+2000,'source-timeout')
            diag.record(root,t+3000,t+5000,'observation-committed')
            diag.record(root,t+60000,t+62000,'observation-committed')
            with sqlite3.connect(root/'cycle-diagnostics.sqlite3') as db:
                rows=db.execute('SELECT * FROM cycles ORDER BY slot').fetchall()
            self.assertEqual(rows,[(t//30000,t,t+2000,'source-timeout'),((t+60000)//30000,t+60000,t+62000,'observation-committed')])
            self.assertEqual(ledger.read_bytes(),b'synthetic ledger')

    def test_retention_and_rollback(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp); t=1796634000000
            diag.record(root,t,t+1,'source-timeout')
            latest=t+diag.KEEP_SLOTS*diag.SLOT_MS
            diag.record(root,latest,latest+1,'observation-committed')
            diag.record(root,t,t+1,'duplicate')
            with sqlite3.connect(root/'cycle-diagnostics.sqlite3') as db:
                self.assertEqual(db.execute('SELECT slot,code FROM cycles').fetchall(),[(latest//30000,'observation-committed')])

    def test_invalid_events_are_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)
            for start,end,code in [(1,2,'arbitrary private text'),(2,1,'duplicate'),(True,2,'duplicate')]:
                with self.assertRaises(ValueError):
                    diag.record(root,start,end,code)
            self.assertFalse((root/'cycle-diagnostics.sqlite3').exists())

if __name__ == '__main__':
    unittest.main()
