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
