import base64
import gzip
import hashlib
import json
import sqlite3
import unittest
from pathlib import Path
from turso_checkpoint import KEY, TABLE, SOURCE, statements, verify


class Tests(unittest.TestCase):
    def test_retention_survives_cache_eviction_and_old_replays(self):
        db=sqlite3.connect(':memory:')
        db.executescript(Path('ops/source-state/external/live-status-schema.sql').read_text())
        def save(key, version):
            db.execute(f'INSERT OR REPLACE INTO {SOURCE} VALUES(?,?,?,?,?)',
                       ('product-audit',key,version,version,'sample-'+version))
        save(KEY,'2')
        for sql in statements():
            db.execute(sql)
        db.execute(f"UPDATE {SOURCE} SET ord='3',stamp='3',payload='latest' WHERE key=?", (KEY,))
        db.execute(f'DELETE FROM {SOURCE} WHERE key=?',(KEY,))
        save(KEY,'1')
        save('default','9')
        for sql in statements():
            db.execute(sql)
        self.assertEqual(db.execute(f'SELECT stamp,payload FROM {TABLE}').fetchall(),[('3','latest')])

    def test_independent_restore(self):
        raw=b'{"status":"ok","total":0,"items":[],"lastCheckedAt":"2026-12-03T00:00:00+00:00"}'
        packet={'format':'gzip-json-v1','sourceAt':json.loads(raw)['lastCheckedAt'],
                'data':base64.b64encode(gzip.compress(raw)).decode(),'sha256':hashlib.sha256(raw).hexdigest()}
        self.assertEqual(verify('1796256000',json.dumps(packet))['originalBytes'],len(raw))
        packet['sha256']='0'*64
        with self.assertRaises(ValueError):
            verify('1796256000',json.dumps(packet))
