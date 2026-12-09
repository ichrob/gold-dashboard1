import json
import sqlite3
import subprocess
import sys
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

    def authority(self,root,restored,issued=None,target_node=None):
        issued=restored['restoredAt'] if issued is None else issued
        value=dict(kind=external.AUTHORITY_KIND,cohort=external.COHORT,
                   manifestSha256=restored['manifestSha256'],identitySha256=restored['identitySha256'],
                   oldWriterStopped=True,sourceStoppedAt=issued,issuedAt=issued,
                   targetNode=external.node_identity() if target_node is None else target_node)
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

    def test_authority_is_bound_to_exact_restored_target_node(self):
        with tempfile.TemporaryDirectory() as folder:
            machine=Path(folder)/'machine-id'; machine.write_text('0123456789abcdef0123456789abcdef\n')
            expected=external.node_identity(machine)
            self.assertTrue(expected.startswith('sha256:'))
            self.assertNotIn('0123456789abcdef',expected)
            source=self.state(Path(folder)/'source'); backup=Path(folder)/'backup'; target=Path(folder)/'target'
            external.backup(source,backup); restored=external.restore(backup,target)
            self.authority(target,restored,target_node=expected)
            self.assertEqual(external.validate_authority(target,expected)['targetNode'],expected)
            with self.assertRaisesRegex(ValueError,'stop not attested'):
                external.validate_authority(target,'sha256:'+'0'*64)
            self.authority(target,restored,issued=restored['restoredAt']-1,target_node=expected)
            with self.assertRaisesRegex(ValueError,'predates target restore'):
                external.validate_authority(target,expected)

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
            epoch=restored['restoredAt']
            with sqlite3.connect(target/'runtime-diagnostics.sqlite3') as db:
                db.execute('CREATE TABLE starts(started_ms INTEGER PRIMARY KEY,boot_sha TEXT)')
                db.executemany('INSERT INTO starts VALUES(?,?)',[(epoch+1000,'a'),(epoch+2000,'b')])
            with sqlite3.connect(target/'cycle-diagnostics.sqlite3') as db:
                db.execute('CREATE TABLE profile_cycles(observation_slot INTEGER,profile TEXT,observation_at INTEGER,source_verified INTEGER)')
                for slot in (100,101,102):
                    db.executemany('INSERT INTO profile_cycles VALUES(?,?,?,1)',
                                   [(slot,p,epoch+3000+(slot-100)*30000) for p in external.PROFILES])
            with sqlite3.connect(target/'ledger.sqlite3') as db:
                db.executemany('INSERT INTO receipts VALUES(?,?,?)',
                               [(slot,str(slot),'{}') for slot in (100,101,102)])
            with sqlite3.connect(target/external.RESEARCH_STATE) as db:
                db.executemany('INSERT INTO review_receipts VALUES(?,?,?,?,?)',
                               [(slot,str(slot),'committed','observed',3000) for slot in (100,101,102)])
            with sqlite3.connect(target/'runtime-diagnostics.sqlite3') as db:
                db.execute('CREATE TABLE resource_samples(ended_ms INTEGER PRIMARY KEY,observation_slot INTEGER,'
                           'duration_ms INTEGER,self_cpu_ms INTEGER,child_cpu_ms INTEGER,total_cpu_ms INTEGER,'
                           'parent_peak_rss_kib INTEGER,child_peak_rss_kib INTEGER,'
                           'conservative_peak_rss_kib INTEGER,state_bytes INTEGER,'
                           'disk_free_bytes INTEGER,status TEXT)')
                db.executemany('INSERT INTO resource_samples VALUES(?,?,?,?,?,?,?,?,?,?,?,?)',
                               [(4000+slot,slot,500,10,40,50,20000,30000,50000,100000,1000000,'committed')
                                for slot in (100,101,102)])
            result=external.acceptance(target)
            self.assertEqual((result['accepted'],result['profiles'],result['freshCycles'],result['researchCycles'],
                              result['resourceCycles'],result['maxCpuMs'],result['conservativePeakRssKiB']),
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
            self.assertGreaterEqual(result['conservativePeakRssKiB'],1)
            self.assertNotIn('owner',result)
            with sqlite3.connect(root/'runtime-diagnostics.sqlite3') as db:
                row=db.execute('SELECT observation_slot,status FROM resource_samples').fetchone()
                self.assertEqual(row,(123,'committed'))
            with self.assertRaisesRegex(ValueError,'status'):
                external.record_resource(root,external.resource_begin(),123,'accepted')
            zero_child=external.resource_begin(); zero_child['childCpuNs']=0
            result=external.record_resource(root,zero_child,125,'blocked')
            self.assertEqual(result['observationSlot'],125)

    def test_resource_receipt_includes_child_cpu_and_conservative_rss(self):
        with tempfile.TemporaryDirectory() as folder:
            root=self.state(Path(folder)/'source')
            started=external.resource_begin()
            subprocess.run([sys.executable,'-c','sum(i*i for i in range(2000000))'],check=True)
            result=external.record_resource(root,started,124,'committed')
            self.assertGreater(result['childCpuMs'],0)
            self.assertGreater(result['childPeakRssKiB'],0)
            self.assertGreaterEqual(result['conservativePeakRssKiB'],result['parentPeakRssKiB'])

    def resource_v2(self,root,rows):
        with sqlite3.connect(root/'runtime-diagnostics.sqlite3') as db:
            db.execute('CREATE TABLE resource_samples(ended_ms INTEGER PRIMARY KEY,observation_slot INTEGER,'
                       'duration_ms INTEGER NOT NULL,self_cpu_ms INTEGER NOT NULL,child_cpu_ms INTEGER NOT NULL,'
                       'total_cpu_ms INTEGER NOT NULL,parent_peak_rss_kib INTEGER NOT NULL,'
                       'child_peak_rss_kib INTEGER NOT NULL,conservative_peak_rss_kib INTEGER NOT NULL,'
                       'state_bytes INTEGER NOT NULL,disk_free_bytes INTEGER NOT NULL,status TEXT NOT NULL)')
            db.executemany('INSERT INTO resource_samples VALUES(?,?,?,?,?,?,?,?,?,?,?,?)',rows)

    def test_resource_receipts_share_real_time_without_collision_or_unbounded_retention(self):
        with tempfile.TemporaryDirectory() as folder:
            root=Path(folder); ended=1765296000123
            statuses=('committed','blocked','failed')
            with patch.object(external.time,'time',return_value=ended/1000):
                for slot in range(1,259):
                    external.record_resource(root,external.resource_begin(),slot,statuses[slot%3])
            with sqlite3.connect(root/'runtime-diagnostics.sqlite3') as db:
                rows=db.execute('SELECT sample_id,ended_ms,observation_slot,status '
                                'FROM resource_samples ORDER BY sample_id').fetchall()
            self.assertEqual(len(rows),256)
            self.assertEqual(len({row[0] for row in rows}),256)
            self.assertEqual([(row[1],row[2],row[3]) for row in rows],
                             [(ended,slot,statuses[slot%3]) for slot in range(3,259)])
            # Retention still uses genuine wall time, even if that clock retreats.
            with patch.object(external.time,'time',return_value=(ended-1)/1000):
                external.record_resource(root,external.resource_begin(),259,'committed')
            with sqlite3.connect(root/'runtime-diagnostics.sqlite3') as db:
                self.assertEqual(db.execute('SELECT sample_id,ended_ms,observation_slot,status '
                                            'FROM resource_samples ORDER BY sample_id').fetchall(),rows)

    def test_timestamp_schema_migrates_all_measurements_and_keeps_same_time_receipt(self):
        with tempfile.TemporaryDirectory() as folder:
            root=Path(folder)
            originals=[(1000,99,10,2,7,9,3000,5000,8000,100,1000,'committed'),
                       (1001,None,20,3,8,11,4000,6000,10000,200,2000,'blocked')]
            self.resource_v2(root,originals)
            with patch.object(external.time,'time',return_value=1):
                external.record_resource(root,external.resource_begin(),124,'committed')
            with sqlite3.connect(root/'runtime-diagnostics.sqlite3') as db:
                rows=db.execute('SELECT * FROM resource_samples ORDER BY sample_id').fetchall()
                schema=db.execute('PRAGMA table_info(resource_samples)').fetchall()
                tables={row[0] for row in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
            self.assertEqual([row[1:] for row in rows[:2]],originals)
            self.assertEqual((rows[2][1],rows[2][2],rows[2][-1]),(1000,124,'committed'))
            self.assertEqual([(row[1],row[5]) for row in schema if row[5]],[('sample_id',1)])
            self.assertEqual(tables,{'resource_samples'})

    def test_timestamp_schema_failure_rolls_back_copy_swap_and_new_receipt(self):
        # Exercise both a populated replacement and a completed swap followed
        # by the new INSERT: neither failure may alter existing measurements.
        for failure in ('copy','receipt'):
            with self.subTest(failure=failure),tempfile.TemporaryDirectory() as folder:
                root=Path(folder); path=root/'runtime-diagnostics.sqlite3'
                original=(1000,99,10,2,7,9,3000,5000,8000,100,1000,'committed')
                self.resource_v2(root,[original])
                connect=sqlite3.connect

                class InterruptedConnection(sqlite3.Connection):
                    def execute(self,sql,parameters=()):
                        result=super().execute(sql,parameters)
                        if sql.startswith('INSERT INTO resource_samples(') and (
                                ('SELECT' in sql if failure=='copy' else 'VALUES' in sql)):
                            raise sqlite3.OperationalError('synthetic receipt interruption')
                        return result

                with patch.object(external.sqlite3,'connect',
                                  side_effect=lambda *a,**k:connect(*a,**k,factory=InterruptedConnection)):
                    with self.assertRaisesRegex(sqlite3.OperationalError,'synthetic receipt interruption'):
                        external.record_resource(root,external.resource_begin(),124,'committed')
                with connect(path) as db:
                    self.assertEqual(db.execute('SELECT * FROM resource_samples').fetchall(),[original])
                    schema=db.execute('PRAGMA table_info(resource_samples)').fetchall()
                    self.assertEqual([(row[1],row[5]) for row in schema if row[5]],[('ended_ms',1)])
                    self.assertEqual(db.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall(),
                                     [('resource_samples',)])

                external.record_resource(root,external.resource_begin(),125,'committed')
                with connect(path) as db:
                    self.assertEqual(db.execute('SELECT observation_slot FROM resource_samples '
                                                'ORDER BY sample_id').fetchall(),[(99,),(125,)])

    def test_resource_schema_unknown_columns_remain_untouched(self):
        with tempfile.TemporaryDirectory() as folder:
            root=Path(folder)
            original=(1000,99,10,2,7,9,3000,5000,8000,100,1000,'committed')
            self.resource_v2(root,[original])
            with sqlite3.connect(root/'runtime-diagnostics.sqlite3') as db:
                db.execute('ALTER TABLE resource_samples ADD COLUMN unknown_metric INTEGER')
            with self.assertRaisesRegex(RuntimeError,'unknown resource receipt schema'):
                external.record_resource(root,external.resource_begin(),124,'committed')
            with sqlite3.connect(root/'runtime-diagnostics.sqlite3') as db:
                self.assertEqual(db.execute('SELECT * FROM resource_samples').fetchall(),[original+(None,)])

    def test_parent_only_resource_schema_is_archived_not_promoted(self):
        with tempfile.TemporaryDirectory() as folder:
            root=self.state(Path(folder)/'source')
            with sqlite3.connect(root/'runtime-diagnostics.sqlite3') as db:
                db.execute('CREATE TABLE resource_samples(ended_ms INTEGER PRIMARY KEY,observation_slot INTEGER,'
                           'duration_ms INTEGER NOT NULL,cpu_ms INTEGER NOT NULL,peak_rss_kib INTEGER NOT NULL,'
                           'state_bytes INTEGER NOT NULL,disk_free_bytes INTEGER NOT NULL,status TEXT NOT NULL)')
                db.execute('INSERT INTO resource_samples VALUES(1,99,10,9,8000,100,1000,"committed")')
            result=external.record_resource(root,external.resource_begin(),124,'committed')
            self.assertEqual(result['observationSlot'],124)
            with sqlite3.connect(root/'runtime-diagnostics.sqlite3') as db:
                legacy=db.execute(f'SELECT observation_slot,cpu_ms,peak_rss_kib FROM {external.LEGACY_RESOURCE_TABLE}').fetchall()
                current=db.execute('SELECT observation_slot,total_cpu_ms,conservative_peak_rss_kib '
                                   'FROM resource_samples').fetchall()
                columns={row[1] for row in db.execute('PRAGMA table_info(resource_samples)')}
            self.assertEqual(legacy,[(99,9,8000)])
            self.assertEqual(len(current),1)
            self.assertEqual(current[0][0],124)
            self.assertNotIn('cpu_ms',columns)
            self.assertNotIn('peak_rss_kib',columns)

    def test_resource_schema_failure_rolls_back_rename_and_receipt(self):
        with tempfile.TemporaryDirectory() as folder:
            root=self.state(Path(folder)/'source')
            path=root/'runtime-diagnostics.sqlite3'
            original=(1,99,10,9,8000,100,1000,'committed')
            connect=sqlite3.connect
            with connect(path) as db:
                db.execute('CREATE TABLE resource_samples(ended_ms INTEGER PRIMARY KEY,observation_slot INTEGER,'
                           'duration_ms INTEGER NOT NULL,cpu_ms INTEGER NOT NULL,peak_rss_kib INTEGER NOT NULL,'
                           'state_bytes INTEGER NOT NULL,disk_free_bytes INTEGER NOT NULL,status TEXT NOT NULL)')
                db.execute('INSERT INTO resource_samples VALUES(?,?,?,?,?,?,?,?)',original)

            class InterruptedConnection(sqlite3.Connection):
                def execute(self,sql,parameters=()):
                    if sql.startswith('CREATE TABLE resource_samples('):
                        # The preceding ALTER runs in real SQLite. Abort only
                        # when the replacement table would be created.
                        raise sqlite3.OperationalError('synthetic schema interruption')
                    return super().execute(sql,parameters)

            with patch.object(external.sqlite3,'connect',
                              side_effect=lambda *a,**k:connect(*a,**k,factory=InterruptedConnection)):
                with self.assertRaisesRegex(sqlite3.OperationalError,'synthetic schema interruption'):
                    external.record_resource(root,external.resource_begin(),124,'committed')
            with connect(path) as db:
                self.assertEqual(db.execute('SELECT * FROM resource_samples').fetchall(),[original])
                self.assertIsNone(db.execute("SELECT 1 FROM sqlite_master WHERE name=?",
                                            (external.LEGACY_RESOURCE_TABLE,)).fetchone())

            external.record_resource(root,external.resource_begin(),125,'committed')
            with connect(path) as db:
                self.assertEqual(db.execute(f'SELECT * FROM {external.LEGACY_RESOURCE_TABLE}').fetchall(),[original])
                self.assertEqual(db.execute('SELECT observation_slot FROM resource_samples').fetchall(),[(125,)])

    def test_acceptance_uses_latest_three_after_resource_retention(self):
        with tempfile.TemporaryDirectory() as folder:
            source=self.state(Path(folder)/'source'); backup=Path(folder)/'backup'; target=Path(folder)/'target'
            external.backup(source,backup); restored=external.restore(backup,target); self.authority(target,restored)
            epoch=restored['restoredAt']
            with sqlite3.connect(target/'runtime-diagnostics.sqlite3') as db:
                db.execute('CREATE TABLE starts(started_ms INTEGER PRIMARY KEY,boot_sha TEXT)')
                db.executemany('INSERT INTO starts VALUES(?,?)',[(epoch+1000,'a'),(epoch+2000,'b')])
                external._ensure_resource_schema(db)
            with sqlite3.connect(target/'cycle-diagnostics.sqlite3') as db:
                db.execute('CREATE TABLE profile_cycles(observation_slot INTEGER,profile TEXT,observation_at INTEGER,source_verified INTEGER)')
                for slot in range(100,357):
                    db.executemany('INSERT INTO profile_cycles VALUES(?,?,?,1)',
                                   [(slot,p,epoch+3000+(slot-100)*30000) for p in external.PROFILES])
            with sqlite3.connect(target/'ledger.sqlite3') as db:
                db.executemany('INSERT INTO receipts VALUES(?,?,?)',[(slot,str(slot),'{}') for slot in range(100,357)])
            with sqlite3.connect(target/external.RESEARCH_STATE) as db:
                db.executemany('INSERT OR REPLACE INTO review_receipts VALUES(?,?,?,?,?)',
                               [(slot,str(slot),'committed','observed',3000) for slot in range(100,357)])
            with sqlite3.connect(target/'runtime-diagnostics.sqlite3') as db:
                db.executemany('INSERT INTO resource_samples('
                               'ended_ms,observation_slot,duration_ms,self_cpu_ms,child_cpu_ms,total_cpu_ms,'
                               'parent_peak_rss_kib,child_peak_rss_kib,conservative_peak_rss_kib,'
                               'state_bytes,disk_free_bytes,status) VALUES(?,?,?,?,?,?,?,?,?,?,?,?)',
                               [(10000+slot,slot,500,10,40,50,20000,30000,50000,100000,1000000,'committed')
                                for slot in range(100,357)])
                db.execute('DELETE FROM resource_samples WHERE ended_ms NOT IN '
                           '(SELECT ended_ms FROM resource_samples ORDER BY ended_ms DESC LIMIT 256)')
            result=external.acceptance(target)
            self.assertEqual((result['freshCycles'],result['researchCycles'],result['resourceCycles']),
                             (257,3,3))
            self.assertEqual(result['firstAcceptedAt'],epoch+3000+(354-100)*30000)
            with sqlite3.connect(target/'runtime-diagnostics.sqlite3') as db:
                # Same-clock committed receipts keep their insertion order.
                # A later insert with an older clock, or a blocked attempt,
                # must not replace the newest committed resource evidence.
                db.executemany('INSERT INTO resource_samples('
                               'ended_ms,observation_slot,duration_ms,self_cpu_ms,child_cpu_ms,total_cpu_ms,'
                               'parent_peak_rss_kib,child_peak_rss_kib,conservative_peak_rss_kib,'
                               'state_bytes,disk_free_bytes,status) VALUES(?,?,?,?,?,?,?,?,?,?,?,?)',
                               [(10356,356,600,20,40,60,20000,30000,50000,100000,1000000,'committed'),
                                (10356,356,700,30,40,70,20000,30000,50000,100000,1000000,'committed'),
                                (10355,356,900,50,40,90,20000,30000,50000,100000,1000000,'committed'),
                                (10357,356,900,50,40,90,20000,30000,50000,100000,1000000,'blocked')])
            tied=external.acceptance(target)
            self.assertEqual((tied['resourceCycles'],tied['maxDurationMs'],tied['maxCpuMs']),(3,700,70))
            with sqlite3.connect(target/'cycle-diagnostics.sqlite3') as db:
                db.execute('UPDATE profile_cycles SET profile=? WHERE observation_slot=356 AND profile=?',
                           ('unrelated-study',external.PROFILES[0]))
            with self.assertRaisesRegex(RuntimeError,'8/8'):
                external.acceptance(target)
            with sqlite3.connect(target/'cycle-diagnostics.sqlite3') as db:
                db.execute('UPDATE profile_cycles SET profile=? WHERE observation_slot=356 AND profile=?',
                           (external.PROFILES[0],'unrelated-study'))
                db.execute('INSERT INTO profile_cycles VALUES(?,?,?,1)',
                           (357,external.PROFILES[0],epoch+3000+257*30000))
            with self.assertRaisesRegex(RuntimeError,'8/8'):
                external.acceptance(target)
            with sqlite3.connect(target/'cycle-diagnostics.sqlite3') as db:
                db.execute('DELETE FROM profile_cycles WHERE observation_slot=357')
            with sqlite3.connect(target/'runtime-diagnostics.sqlite3') as db:
                db.execute('DELETE FROM resource_samples WHERE observation_slot=356')
            with self.assertRaisesRegex(RuntimeError,'resource receipts incomplete'):
                external.acceptance(target)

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
