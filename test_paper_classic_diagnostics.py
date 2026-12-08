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


    def test_original_profile_codes_distinguish_source_rule_product_and_wait(self):
        t=1796634000000
        market=dict(dataAt=t-1000,analysisBarAt=t-300000,direction='NEUTRAL',ready=True,priceFresh=True)
        control=dict(checkedAt=t,reason='Einstieg wartet: Stopp-/Zielplan nicht gültig')
        def row(m=market,c=control,had=False,spot=t-1000):
            return diag.profile_observation(diag.PROFILES[0],t,spot,m,c,had)
        self.assertEqual(row()['category'],'no_signal')
        self.assertEqual(row()['sourceAt'],t-1000)
        self.assertEqual(row()['signalBarAt'],t-300000)
        self.assertEqual(row(spot=t-2000)['category'],'source_gap')
        self.assertEqual(row(m=dict(market,ready=False))['category'],'other')
        directed=dict(market,direction='SHORT')
        self.assertEqual(row(m=directed,c=dict(control,reason='Kein passendes belegtes Produkt'))['category'],'product_gap')
        self.assertEqual(row(m=directed,c=dict(control,reason='Tagesverlustgrenze'))['category'],'rule_block')
        self.assertEqual(row(m=directed,had=True)['category'],'existing_position')
        self.assertEqual(row(m=directed,c=dict(control,reason='Neuer Simulationsfall gespeichert',activeCase='private'))['category'],'entered')
        self.assertNotIn('private',str(row(m=directed,c=dict(control,reason='Neuer Simulationsfall gespeichert',activeCase='private'))))
        inconsistent=row(m=directed,c=dict(control,reason='Neuer Simulationsfall gespeichert',activeCase='private'),spot=t-2000)
        self.assertEqual(inconsistent['category'],'entered')
        self.assertFalse(inconsistent['sourceVerified'])
        self.assertIsNone(row(c=dict(control,checkedAt=t-1)))

    def test_profile_rows_use_original_observation_slot_not_attempt_slot(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp); t=1796634000000
            now=t+31000
            rows=[diag.profile_observation(p,now,now-1000,
                dict(dataAt=now-1000,analysisBarAt=now-300000,direction='NEUTRAL',ready=True,priceFresh=True),
                dict(checkedAt=now,reason='ABWARTEN: kein bestätigter gültiger Goldplan'),False) for p in diag.PROFILES]
            summary=diag.record(root,t,now+1000,'observation-committed',rows)
            self.assertEqual(summary['receiptStatus'],'complete')
            self.assertEqual((summary['missingReceipts'],summary['invalidReceipts']),(0,0))
            self.assertEqual((summary['lastEightSlot'],summary['lastEightAt']),(now//30000,now))
            diag.record(root,t,now+1000,'observation-committed',rows)
            duplicate=diag.record(root,now+30000,now+31000,'duplicate')
            self.assertEqual(duplicate['receiptStatus'],'duplicate')
            self.assertEqual(duplicate['missingReceipts'],len(diag.PROFILES))
            self.assertEqual(duplicate['lastEightSlot'],now//30000)
            with sqlite3.connect(root/'cycle-diagnostics.sqlite3') as db:
                self.assertEqual(db.execute('SELECT COUNT(*) FROM profile_cycles').fetchone()[0],len(diag.PROFILES))
                self.assertEqual(db.execute('SELECT DISTINCT observation_slot,source_at,signal_bar_at,category FROM profile_cycles').fetchall(),
                    [(now//30000,now-1000,now-300000,'no_signal')])
            with self.assertRaises(ValueError):diag.record(root,t,now+1000,'duplicate',rows)
            with self.assertRaises(ValueError):diag.record(root,t,now+1000,'observation-committed',rows[:-1])

    def test_writer_commit_evidence_does_not_change_receipt_or_replay(self):
        import json
        from datetime import datetime,timezone
        from unittest.mock import patch
        import paper_classic_writer as writer
        now=writer.EARLIEST+4*3600000
        stamp=now-1000
        market=dict(dataAt=stamp,analysisBarAt=now-300000,direction='NEUTRAL',ready=True,priceFresh=True,
                    price=4000.,session={'entryAllowed':True},score=50)
        analysis=dict(market=market,monitoring={},selection={'choices':[]},
                      learningPolicy={'expiresAt':now+60000})
        observation=dict(now=now,bundle={'spots':dict(xaus=4000.,is_genuine_xauusd_spot=True,xaus_is_spot=True,
                   spot_price_as_of=datetime.fromtimestamp(stamp/1000,timezone.utc).isoformat())},quotes={},products=[])
        with tempfile.TemporaryDirectory() as tmp:
            path=Path(tmp)/'synthetic.sqlite3'
            with patch.object(writer.simulation.background_push,'degiro_session',return_value='trading'), patch.object(writer.subprocess,'run',return_value=subprocess.CompletedProcess([],0,stdout=json.dumps(analysis))), patch.object(writer.accounts,'assert_ready'), patch.object(writer,'ACTIVE_PROFILES',tuple(writer.CAPITAL)), patch.object(diag,'PROFILES',tuple(writer.CAPITAL)), patch.object(writer,'profile_selections',return_value={p:{'choices':[]} for p in writer.CAPITAL}):
                result=writer.book(path,observation,{},lambda:now+1000)
                self.assertEqual(result['status'],'booked')
                self.assertEqual(len(result['profileEvidence']),4)
                self.assertTrue(all(r['sourceAt']==stamp and r['category']=='no_signal' for r in result['profileEvidence']))
                with sqlite3.connect(path) as db:
                    row=db.execute('SELECT slot,input_sha,result FROM receipts').fetchone()
                    self.assertEqual(json.loads(row[2]),result['accounts'])
                duplicate=writer.book(path,observation,{},lambda:now+1000)
                self.assertEqual(duplicate,{'status':'duplicate','accounts':result['accounts']})
                with sqlite3.connect(path) as db:
                    self.assertEqual(db.execute('SELECT slot,input_sha,result FROM receipts').fetchall(),[row])
                # A passive classifier failure must never retry or undo a committed slot.
                later=dict(observation,now=now+30000)
                with patch.object(diag,'profile_observation',side_effect=ValueError('synthetic diagnostics failure')):
                    result2=writer.book(path,later,{},lambda:now+31000)
                self.assertEqual(result2['status'],'booked')
                self.assertNotIn('profileEvidence',result2)
                with sqlite3.connect(path) as db:
                    self.assertEqual(db.execute('SELECT COUNT(*) FROM receipts').fetchone()[0],2)

if __name__ == '__main__':
    unittest.main()

