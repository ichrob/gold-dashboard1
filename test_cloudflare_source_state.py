import copy
import gzip
import io
import sys
import unittest
from unittest.mock import MagicMock, patch
from urllib.error import HTTPError

import candle_reliability as candles
import cloudflare_source_state as external


class CloudflareSourceTests(unittest.TestCase):
    def read_snapshot(self, raw, encoding=None):
        opener = MagicMock()
        response = opener.open.return_value.__enter__.return_value
        response.headers = {} if encoding is None else {'Content-Encoding': encoding}
        response.read.side_effect = io.BytesIO(raw).read
        with patch.object(external, 'build_opener', return_value=opener):
            result = external.exchange('GET', 'test')
        self.assertEqual(opener.open.call_args.args[0].get_header('Accept-encoding'), 'gzip')
        return result

    def test_compressed_and_plain_snapshots_have_identical_results(self):
        raw = b'{"revision":42}'
        zipped = gzip.compress(raw)
        with patch.object(external, '_record_transfer') as record:
            self.assertEqual(self.read_snapshot(zipped, 'gzip'), self.read_snapshot(raw))
            self.assertEqual([c.args for c in record.call_args_list], [
                ('/get-gzip', len(zipped)), ('/get-gzip-decoded', len(raw)),
                ('/get-identity', len(raw))])

    def test_snapshot_limits_and_invalid_responses(self):
        raw = b'0' + b' ' * (external.MAX_STATE_BYTES - 1)
        self.assertEqual(self.read_snapshot(gzip.compress(raw), 'gzip'), 0)
        for body, encoding in [(raw + b' ', None), (gzip.compress(raw + b' '), 'gzip'),
                               (gzip.compress(raw)[:-3], 'gzip'), (b'0', 'br')]:
            with self.subTest(encoding=encoding), self.assertRaises((OSError, EOFError)):
                self.read_snapshot(body, encoding)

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

    @patch.dict('os.environ', BOB_SOURCE_D1_TOKEN='test')
    def test_same_owner_replay_skips_put_but_new_clock_and_owner_do_not(self):
        db = MagicMock()
        clock = candles.time.time()
        owner = clock - 100
        row = {'payload': {}, 'owner': owner, 'revision': 1}
        writes = []

        def exchange(method, token, packet=None):
            nonlocal row
            if method == 'GET':
                return copy.deepcopy(row)
            writes.append(copy.deepcopy(packet))
            row = dict(copy.deepcopy(packet), revision=packet['revision'] + 1)

        packet = {'ownerStartedAt': owner, 'statistics': {
            'analysis/1m': {'state': 'current', 'checkedAt': clock - 20}}}
        with patch.object(external, 'exchange', side_effect=exchange):
            first = external.handle('write', packet, db)
            self.assertEqual(first['acceptedObservations'], 1)
            revision = row['revision']
            original = copy.deepcopy(row)
            with patch.object(external, '_record_transfer') as record:
                replay = external.handle('write', packet, db)
                record.assert_called_once_with('/put-skipped-replay', 0)
            self.assertEqual(replay['acceptedObservations'], 0)
            self.assertEqual(replay['statistics'], first['statistics'])
            self.assertTrue(replay['acceptsObservationPair'])
            self.assertEqual(row, original)
            self.assertEqual(len(writes), 1)
            newer = copy.deepcopy(packet)
            newer['statistics']['analysis/1m']['checkedAt'] = clock - 10
            self.assertEqual(external.handle('write', newer, db)['acceptedObservations'], 1)
            self.assertEqual(row['revision'], revision + 1)
            new_owner = dict(newer, ownerStartedAt=owner + 1)
            self.assertEqual(external.handle('write', new_owner, db)['acceptedObservations'], 0)
            self.assertEqual(row['revision'], revision + 2)
            self.assertEqual(row['owner'], owner + 1)
            self.assertEqual(len(writes), 3)
            db.assert_not_called()

    def test_egress_counts_acknowledged_put_body_only(self):
        opener = MagicMock()
        response = opener.open.return_value.__enter__.return_value
        response.status = 204
        packet = {'revision': 1, 'owner': 2, 'payload': {}}
        with patch.object(external, 'build_opener', return_value=opener), \
                patch.object(external, '_record_transfer') as record:
            external.exchange('PUT', 'test', packet)
            req = opener.open.call_args.args[0]
            record.assert_called_once_with('/put-acknowledged', len(req.data))
            record.reset_mock()
            response.status = 200
            with self.assertRaises(OSError):
                external.exchange('PUT', 'test', packet)
            record.assert_not_called()

    def test_egress_report_contains_fixed_categories_and_no_payload(self):
        from json_egress_counter import EgressCounter
        counter = EgressCounter(routes={'/put-acknowledged', '/put-skipped-replay'})
        with patch.object(external, '_TRANSFER', counter), \
                patch('json_egress_counter.time.time', side_effect=[1, 2, 3601]), \
                patch('builtins.print') as log:
            external._record_transfer('/put-acknowledged', 123)
            external._record_transfer('/put-skipped-replay', 0)
            external._record_transfer('/put-acknowledged', 456)
        log.assert_called_once_with(
            'BOB_SOURCE_STATE_EGRESS {"utcHour":0,"routes":{"/put-acknowledged":[1,123],"/put-skipped-replay":[1,0]}}',
            flush=True)
