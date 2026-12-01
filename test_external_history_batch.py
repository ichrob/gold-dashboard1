import hashlib
import json
import os
from pathlib import Path
import tempfile
import unittest
import zipfile

import evidence_archive
import external_history_batch as batch


@unittest.skipUnless(os.getenv('BOB_TEST_DATABASE_URL'), 'isolated PostgreSQL required')
class ExternalHistoryTests(unittest.TestCase):
    def test_replay_preserves_repeated_events_and_reports_missing_decision_days(self):
        import psycopg
        segments = [
            ('bob_diagnostic_history', [('id','text'),('recorded_at','timestamp with time zone'),('stage','text'),('payload','jsonb')],
             b'a\t2026-11-29 00:01+00\tinput\t{}\nb\t2026-11-29 00:02+00\tinput\t{}\n'),
            ('bob_metric_checks', [('version','text'),('scope','text'),('bar_at','bigint'),('checked_at','bigint'),('payload','jsonb')],
             b'v1\tdmi:test\t1\t1796032800000\t{"status":"matched"}\n'),
            ('bob_knowledge_snapshots', [('area','text'),('slot','bigint'),('summary','jsonb')], b''),
        ]
        manifest = dict(version=evidence_archive.VERSION,createdAt='2026-12-01T08:00:00+00:00',tables=[])
        with tempfile.TemporaryDirectory() as temp, psycopg.connect(os.environ['BOB_TEST_DATABASE_URL'],autocommit=True) as conn:
            path = Path(temp)/'evidence.zip'
            with zipfile.ZipFile(path,'w') as z:
                for i,(name,columns,data) in enumerate(segments):
                    file = f'{i}.copy'
                    manifest['tables'].append(dict(name=name,columns=columns,segment=0,file=file,
                        bytes=len(data),rows=data.count(b'\n'),sha256=hashlib.sha256(data).hexdigest()))
                    z.writestr(file,data)
                z.writestr('manifest.json',json.dumps(manifest))
            digest=evidence_archive.digest(path)
            indexed=[]
            first=batch.evaluate(conn,path,digest,lambda page,*ref:indexed.extend(page))
            self.assertEqual([v[0] for v in sorted(indexed)],['a','b'])
            self.assertEqual(indexed[0][2],indexed[1][2])
            self.assertEqual(first,batch.evaluate(conn,path,digest))
            self.assertEqual(first['missingTables'],[])
            self.assertEqual(first['diagnosticStageCounts'],{'input':2})
            self.assertEqual(first['quality']['families']['dmi']['counts']['matched'],1)
            self.assertEqual(first['weekly']['status'],'not-observed')
            with self.assertRaises(ValueError):
                batch.evaluate(conn,path,'0'*64)
