"""Exercise exact delta archive identities without production services."""
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock

import cloudflare_candle_history_r2 as archive
from test_cloudflare_candle_delta import KEY, NOW
from test_cloudflare_candle_history_receipt import sample


class CandleArchiveDeltaTests(unittest.TestCase):
    def test_only_unarchived_identity_is_staged_and_verified(self):
        first, new = sample()
        new['open_time'] = first['open_time']
        new['payload']['openTime'] = first['open_time']
        identity = (first['open_time'], first['fingerprint'])
        archived = {identity: archive.canonical(first)}
        conn = Mock()
        conn.execute.return_value.fetchall.return_value = [
            tuple(row[k] for k in ('source_key','open_time','fingerprint','payload','recorded_at'))
            for row in (first, new)]
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            args = (conn, KEY, 'a'*64, first['open_time'], first['open_time']+60000)
            manifest, count = archive.stage_delta(*args, archived, root, NOW)
            self.assertEqual(count, 2)
            self.assertEqual(manifest['version'], 2)
            self.assertEqual(manifest['delta']['base'], 'a'*64)
            page = manifest['pages'][0]
            payload = (root/page['compressedSha256']).read_bytes()
            self.assertEqual(archive.restore(page, payload, now=NOW), [new])
            self.assertEqual(archive.stage_delta(*args, archived, root, NOW)[0], manifest)
            with self.assertRaisesRegex(ValueError, 'differs'):
                archive.stage_delta(*args, {identity:'changed'}, root, NOW)
            with self.assertRaisesRegex(ValueError, 'absent'):
                archive.stage_delta(*args, {**archived, (new['open_time'],'b'*64):'missing'}, root, NOW)
            all_archived = {**archived, (new['open_time'],new['fingerprint']):archive.canonical(new)}
            self.assertEqual(archive.stage_delta(*args, all_archived, root, NOW), (None, 2))

    def test_restored_hour_delta_preserves_identity_and_never_uses_postgres(self):
        import sqlite3
        from candle_reliability import SOURCES
        from cloudflare_candle_backup_stage import source_receipt
        first, new = sample()
        key = "biquote/1h"
        step = 3600000
        # An hour must already be closed at the fixed fixture time.
        start = int(NOW * 1000) // step * step - step
        for row in (first, new):
            row["source_key"] = key
            row["open_time"] = start
            row["payload"]["openTime"] = start
            row["payload"]["source"] = SOURCES["biquote"]
        new["payload"]["high"] += 1
        rows = [first, new]
        with tempfile.TemporaryDirectory() as tmp, sqlite3.connect(":memory:") as scratch:
            root=Path(tmp)
            scratch.execute("CREATE TABLE candle_stage(source_key TEXT,open_time INTEGER,fingerprint TEXT,row_json TEXT)")
            scratch.executemany("INSERT INTO candle_stage VALUES(?,?,?,?)", [
                (r["source_key"],r["open_time"],r["fingerprint"],archive.canonical(r)) for r in rows])
            staged={"archiveSha256":"a"*64,"rows":2}
            receipt=source_receipt(scratch,staged,now=NOW)
            archived={(start, first["fingerprint"]):archive.canonical(first)}
            args=(scratch,staged,receipt,key,"b"*64,start,start+step,archived,root,NOW)
            manifest,count=archive.stage_restored_delta(*args)
            self.assertEqual(count,2)
            self.assertEqual(manifest["key"],key)
            page=manifest["pages"][0]
            self.assertEqual(archive.restore(page,(root/page["compressedSha256"]).read_bytes(),now=NOW),[new])
            bad=list(args);bad[2]=dict(receipt,sha256="0"*64)
            with self.assertRaisesRegex(ValueError,"receipt mismatch"):
                archive.stage_restored_delta(*bad)
            bad=list(args);bad[5]=start+1
            with self.assertRaisesRegex(ValueError,"Invalid original delta window"):
                archive.stage_restored_delta(*bad)
            self.assertFalse(archive.valid_delta_window(key,"b"*64,start,start+257*step,NOW))
