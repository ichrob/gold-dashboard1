import copy
import sys
import unittest
from unittest.mock import MagicMock, patch
from urllib.error import HTTPError

import candle_reliability as candles
import cloudflare_source_state as external


class CloudflareSourceTests(unittest.TestCase):
    def test_weekend_skips_restore_reads_and_writes(self):
        background = MagicMock()
        background.gold_weekend_seconds_remaining.return_value = 7200
        with patch.dict(sys.modules, server=MagicMock(), background_push=background), \
                patch.dict(candles._STORAGE), patch.object(candles, 'restore') as restore, \
                patch.object(candles, 'cycle') as cycle, \
                patch.object(candles.time, 'sleep', side_effect=KeyboardInterrupt) as sleep:
            with self.assertRaises(KeyboardInterrupt):
                candles._loop()
            self.assertEqual(candles._STORAGE['state'], 'weekend-paused')
            sleep.assert_called_once_with(7200)
            restore.assert_not_called()
            cycle.assert_not_called()

    @patch.dict('os.environ', BOB_SOURCE_D1_TOKEN='test')
    def test_migrate_once_then_preserve_original_observations_on_retry(self):
        db = MagicMock()
        db.return_value.__enter__.return_value.execute.return_value.fetchone.return_value = (5,)
        clock = candles.time.time()
        row = None
        collide = False

        def exchange(method, token, packet=None):
            nonlocal row, collide
            if method == 'GET':
                return copy.deepcopy(row)
            if collide:
                collide = False
                raise HTTPError('test', 409, 'conflict', {}, None)
            row = dict(packet, revision=packet['revision'] + 1)

        with patch.object(external, 'exchange', side_effect=exchange):
            self.assertEqual(external.handle('read', {}, db), {'statistics': {}})
            collide = True
            packet = {'ownerStartedAt': clock - 60,
                      'previousObservation': {'analysis/1m': {'state': 'unavailable', 'checkedAt': clock - 30}},
                      'statistics': {'analysis/1m': {'state': 'current', 'checkedAt': clock}}}
            reply = external.handle('write', packet, db)
            stats = reply['statistics']['analysis/1m']
            self.assertEqual(stats['badSeconds'], 30)
            self.assertEqual(stats['incidents'], 1)
            self.assertTrue(reply['acceptsObservationPair'])
            self.assertEqual(external.handle('read', {}, db)['statistics']['analysis/1m'], stats)
            old = dict(packet, ownerStartedAt=clock - 120)
            external.handle('write', old, db)
            self.assertEqual(row['revision'], 2)
            db.assert_called_once()

    def test_upstream_http_failure_evidence_preserves_error_without_secrets(self):
        for method, code in (('GET', 429), ('PUT', 500), ('PUT', 409)):
            with self.subTest(method=method, code=code):
                error = HTTPError('https://private.invalid/path', code, 'private-body', {}, None)
                opener = MagicMock()
                opener.open.side_effect = error
                with patch.object(external, 'build_opener', return_value=opener), \
                        patch('builtins.print') as log:
                    with self.assertRaises(HTTPError) as raised:
                        external.exchange(method, 'private-token')
                    self.assertIs(raised.exception, error)
                    opener.open.assert_called_once()
                    if code == 409:
                        log.assert_not_called()
                    else:
                        log.assert_called_once_with(
                            f'BOB_SOURCE_D1_HTTP method={method} status={code}', flush=True)

    @patch.dict('os.environ', BOB_SOURCE_D1_TOKEN='test')
    def test_external_failure_does_not_reactivate_postgres(self):
        db = MagicMock()
        with patch.object(external, 'exchange', side_effect=OSError):
            with self.assertRaises(OSError):
                external.handle('read', {}, db)
        db.assert_not_called()
