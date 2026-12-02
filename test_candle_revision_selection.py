import unittest

from candle_revision_selection import capture, resolve


class CandleSelectionTests(unittest.TestCase):
    def test_corrections_numeric_representation_and_order(self):
        a = dict(openTime=3600000, close=5.0, low=4, high=7, open=4, source='XAUS')
        b = dict(a, openTime=7200000, close=6)
        pins = capture([b, a])
        archive = [dict(open_time=a['openTime'], payload=dict(a, close=5)),
                   dict(open_time=a['openTime'], payload=dict(a, close=6)),
                   dict(open_time=b['openTime'], payload=dict(b, close=6.0))]
        observed = resolve(pins, archive)
        self.assertEqual(observed, [b, a])
        self.assertIs(type(observed[0]['close']), int)
        self.assertIs(type(observed[1]['close']), float)
        with self.assertRaisesRegex(ValueError, 'Missing pinned'):
            resolve(pins, archive[1:])
        for field in ('source', 'openTime'):
            changed = dict(archive[0], payload=dict(archive[0]['payload'], **{field: 'other'}))
            with self.assertRaisesRegex(ValueError, 'Missing pinned'):
                resolve(pins, [changed, *archive[1:]])

    def test_replay_from_native_observation_at_cutoff(self):
        import hashlib
        import io
        import json
        from datetime import datetime, timezone
        from unittest.mock import Mock
        from candle_revision_selection import read_external

        row = dict(openTime=3600000, open=5, high=7, low=4, close=6.0)
        raw = json.dumps(dict(row, close=6))
        native = dict(open_time=3600000, payload=raw, digest=hashlib.sha256(raw.encode()).hexdigest(),
                      d1_first_seen_ms=7200000)
        cutoff = datetime.fromtimestamp(7200, timezone.utc)
        page = dict(key='xaus/1h', manifest='a' * 64, asOf='1970-01-01T02:00:00.000000Z',
                    firstOpenTime=3600000, lastOpenTime=3600000, archiveRevisions=[], d1Revisions=[native])
        opener = Mock()
        def replay():
            opener.open.return_value = io.BytesIO(json.dumps(page).encode())
            return read_external(capture([row]), page['key'], page['manifest'], cutoff, opener, 'test')
        self.assertIs(type(replay()[0]['close']), float)
        native['d1_first_seen_ms'] += 1
        with self.assertRaisesRegex(ValueError, 'Invalid external candle revision'):
            replay()
        native.update(d1_first_seen_ms=7200000, digest='0' * 64)
        with self.assertRaisesRegex(ValueError, 'Invalid external candle revision'):
            replay()
