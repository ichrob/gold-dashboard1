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
