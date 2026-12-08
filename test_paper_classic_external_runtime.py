import json
import sqlite3
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

import paper_classic_external as external


class ExternalRuntimeTest(unittest.TestCase):
    def state(self,root):
        root=Path(root); root.mkdir(); (root/'owner').write_text('test-owner')
        (root/'policy.json').write_text('{}'); (root/'products.json').write_text('{}')
        with sqlite3.connect(root/'ledger.sqlite3') as db:
            db.execute('CREATE TABLE writer_identity(cohort,owner)')
            db.execute('INSERT INTO writer_identity VALUES(?,?)',(external.COHORT,'test-owner'))
            db.execute('CREATE TABLE continuation_import(profile PRIMARY KEY,source_sha,manifest_sha,segment_sha)')
            db.executemany('INSERT INTO continuation_import VALUES(?,?,?,?)',
                           [(p,'a','b','c') for p in external.CONTINUATIONS])
            db.execute('CREATE TABLE receipts(slot INTEGER PRIMARY KEY,input_sha,result)')
            db.execute('INSERT INTO receipts VALUES(1,"a","{}")')
            for profile in external.PROFILES:
                db.execute(f'CREATE TABLE {external._table(profile,"control")}(id INTEGER PRIMARY KEY,payload TEXT)')
                campaign='original-'+profile if profile in external.CONTINUATIONS else external.COHORT
                value=dict(portfolio=profile,version='v1',campaign=campaign,startAt=1,endAt=2,
                           enabled=True,status='running',initialCapital=1000)
                db.execute(f'INSERT INTO {external._table(profile,"control")} VALUES(1,?)',(json.dumps(value),))
        with sqlite3.connect(root/external.RESEARCH_STATE) as db:
            db.execute('CREATE TABLE review(id TEXT PRIMARY KEY,active INTEGER,payload TEXT)')
            db.execute('CREATE TABLE review_receipts(slot INTEGER PRIMARY KEY,input_sha TEXT,state TEXT,outcome TEXT,observed_at INTEGER)')
            db.execute('INSERT INTO review_receipts VALUES(1,"a","committed","observed",1)')
        return root

    def authority(self,root,restored,issued=2000):
        value=dict(kind=external.AUTHORITY_KIND,cohort=external.COHORT,
                   manifestSha256=restored['manifestSha256'],identitySha256=restored['identitySha256'],
                   oldWriterStopped=True,sourceStoppedAt=1000,issuedAt=issued,targetNode='test-arm64')
        (root/'authority.json').write_text(json.dumps(value)); return value

    def test_backup_restore_is_private_atomic_and_no_overwrite(self):
        with tempfile.TemporaryDirectory() as folder:
            source=self.state(Path(folder)/'source'); backup=Path(folder)/'backup'; target=Path(folder)/'target'
            result=external.backup(source,backup)
            self.assertEqual((result['profiles'],result['lastReceiptSlot']),(8,1))
            self.assertIn(external.RESEARCH_STATE,result['files'])
            self.assertNotIn('test-owner',(backup/'manifest.json').read_text())
            restored=external.restore(backup,target)
            self.assertEqual(external.validate_ledger(target)['identitySha256'],result['identitySha256'])
            with self.assertRaises(FileExistsError): external.restore(backup,target)
            self.authority(target,restored)
            self.assertTrue(external.preflight(target,True,'Linux','aarch64')['authority'])

    def test_tampering_wrong_arch_and_unattested_source_stop_fail_closed(self):
        with tempfile.TemporaryDirectory() as folder:
            source=self.state(Path(folder)/'source'); backup=Path(folder)/'backup'; target=Path(folder)/'target'
            external.backup(source,backup); (backup/'policy.json').write_text('{"changed":true}')
            with self.assertRaisesRegex(ValueError,'digest'): external.restore(backup,target)
            with self.assertRaisesRegex(RuntimeError,'Linux ARM64'):
                external.preflight(source,False,'Linux','x86_64')
            with self.assertRaises(FileNotFoundError): external.validate_authority(source)

    def test_acceptance_requires_restart_and_three_fresh_eight_profile_cycles(self):
        with tempfile.TemporaryDirectory() as folder:
            source=self.state(Path(folder)/'source'); backup=Path(folder)/'backup'; target=Path(folder)/'target'
            external.backup(source,backup); restored=external.restore(backup,target); self.authority(target,restored)
            with sqlite3.connect(target/'runtime-diagnostics.sqlite3') as db:
                db.execute('CREATE TABLE starts(started_ms INTEGER PRIMARY KEY,boot_sha TEXT)')
                db.executemany('INSERT INTO starts VALUES(?,?)',[(1500,'a'),(2500,'b')])
            with sqlite3.connect(target/'cycle-diagnostics.sqlite3') as db:
                db.execute('CREATE TABLE profile_cycles(observation_slot INTEGER,profile TEXT,observation_at INTEGER,source_verified INTEGER)')
                for slot in (100,101,102):
                    db.executemany('INSERT INTO profile_cycles VALUES(?,?,?,1)',
                                   [(slot,p,3000+(slot-100)*30000) for p in external.PROFILES])
            with sqlite3.connect(target/'ledger.sqlite3') as db:
                db.executemany('INSERT INTO receipts VALUES(?,?,?)',
                               [(slot,str(slot),'{}') for slot in (100,101,102)])
            with sqlite3.connect(target/external.RESEARCH_STATE) as db:
                db.executemany('INSERT INTO review_receipts VALUES(?,?,?,?,?)',
                               [(slot,str(slot),'committed','observed',3000) for slot in (100,101,102)])
            with sqlite3.connect(target/'runtime-diagnostics.sqlite3') as db:
                db.execute('CREATE TABLE resource_samples(ended_ms INTEGER PRIMARY KEY,observation_slot INTEGER,'
                           'duration_ms INTEGER,cpu_ms INTEGER,peak_rss_kib INTEGER,state_bytes INTEGER,'
                           'disk_free_bytes INTEGER,status TEXT)')
                db.executemany('INSERT INTO resource_samples VALUES(?,?,?,?,?,?,?,?)',
                               [(4000+slot,slot,500,50,50000,100000,1000000,'committed')
                                for slot in (100,101,102)])
            result=external.acceptance(target)
            self.assertEqual((result['accepted'],result['profiles'],result['freshCycles'],result['researchCycles'],
                              result['resourceCycles'],result['maxCpuMs'],result['peakRssKiB']),
                             (True,8,3,3,3,50,50000))
            with sqlite3.connect(target/external.RESEARCH_STATE) as db:
                db.execute("UPDATE review_receipts SET state='failed' WHERE slot=102")
            with self.assertRaisesRegex(RuntimeError,'six-arm'):
                external.acceptance(target)
            with sqlite3.connect(target/external.RESEARCH_STATE) as db:
                db.execute("UPDATE review_receipts SET state='committed' WHERE slot=102")
            with sqlite3.connect(target/'cycle-diagnostics.sqlite3') as db:
                db.execute('UPDATE profile_cycles SET source_verified=0 WHERE observation_slot=102 AND profile=?',(external.PROFILES[0],))
            with self.assertRaisesRegex(RuntimeError,'six-arm'): external.acceptance(target)

    def test_resource_receipt_is_bounded_redacted_and_required(self):
        with tempfile.TemporaryDirectory() as folder:
            root=self.state(Path(folder)/'source')
            with sqlite3.connect(root/'runtime-diagnostics.sqlite3') as db:
                db.execute('CREATE TABLE starts(started_ms INTEGER PRIMARY KEY,boot_sha TEXT)')
            started=external.resource_begin(); time.sleep(.001)
            result=external.record_resource(root,started,123,'committed')
            self.assertEqual((result['observationSlot'],result['status']),(123,'committed'))
            self.assertGreaterEqual(result['peakRssKiB'],1)
            self.assertNotIn('owner',result)
            with sqlite3.connect(root/'runtime-diagnostics.sqlite3') as db:
                row=db.execute('SELECT observation_slot,status FROM resource_samples').fetchone()
                self.assertEqual(row,(123,'committed'))
            with self.assertRaisesRegex(ValueError,'status'):
                external.record_resource(root,external.resource_begin(),123,'accepted')

    def test_systemd_unit_is_single_fail_closed_and_bounded(self):
        unit=(Path(__file__).parent/'ops/classic-external/bob-classic.service').read_text()
        self.assertEqual(unit.count('\nExecStart='),1)
        self.assertIn('preflight --require-authority',unit)
        self.assertIn('Restart=on-failure',unit)
        self.assertIn('StartLimitBurst=6',unit)
        self.assertIn('BOB_EARLY_WARNING_REVIEW=1',unit)
        self.assertNotIn('kill -',unit.lower())
        self.assertNotIn('render',unit.lower())


if __name__=='__main__': unittest.main()
