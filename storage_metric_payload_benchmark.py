"""Offline, bounded lossless metric template benchmark; no database or Drive I/O.

Caller supplies up to 256 original (version, scope, bar_at, checked_at, payload)
rows from an authorized read-only sample. Only aggregate sizes leave this module.
No production format or savings claim: test candidate representation first.
"""
import json
import math

MAX_ROWS = 256
MAX_BYTES = 65536
COLD_TAGS = {'_bobColdMetricV1', '_bobColdMetricV2'}


def encoded(value):
    return json.dumps(value, sort_keys=True, separators=(',', ':'),
                      ensure_ascii=False, allow_nan=False).encode('utf-8')


def benchmark(rows):
    """Share exactly equal bodies per version/scope, retaining every clock/key.

    checkedAt and an optional numeric at are factored out of the JSON body,
    not erased; their exact values are stored with each event. The envelope's
    checked_at and bar_at are independent. Missing at stays missing.
    Any cold pointer, oversized or malformed row is excluded and counted.
    """
    if not isinstance(rows, (list, tuple)) or len(rows) > MAX_ROWS:
        raise ValueError('bounded original sample required')
    originals, templates, events, lookup = [], [], [], {}
    excluded = 0
    for row in rows:
        if not isinstance(row, (list, tuple)) or len(row) != 5:
            excluded += 1
            continue
        version, scope, bar, checked, payload = row
        if (not isinstance(version, str) or not isinstance(scope, str)
                or type(bar) is not int or type(checked) is not int
                or not isinstance(payload, dict) or COLD_TAGS.intersection(payload)
                or type(payload.get('checkedAt')) not in (int, float)
                or not math.isfinite(payload['checkedAt'])):
            excluded += 1
            continue
        original = list(row)
        try:
            raw = encoded(original)
            has_at = (type(payload.get('at')) in (int, float)
                      and math.isfinite(payload['at']))
            body = {k: v for k, v in payload.items()
                    if k != 'checkedAt' and not (k == 'at' and has_at)}
            key = encoded([version, scope, body])
        except (ValueError, TypeError, OverflowError):
            excluded += 1
            continue
        if len(raw) > MAX_BYTES:
            excluded += 1
            continue
        if key not in lookup:
            lookup[key] = len(templates)
            templates.append([version, scope, body])
        originals.append(original)
        event = [lookup[key], bar, checked, payload['checkedAt']]
        if has_at:
            event.append(payload['at'])
        events.append(event)
    restored = []
    for ref, bar, checked, payload_checked, *at in events:
        version, scope, body = templates[ref]
        payload = dict(body, checkedAt=payload_checked)
        if at:
            payload['at'] = at[0]
        restored.append([version, scope, bar, checked, payload])
    original_bytes = encoded(originals)
    if encoded(restored) != original_bytes:
        raise ValueError('exact roundtrip failed')
    compact_bytes = encoded({'templates': templates, 'events': events})
    return {'sampledRows': len(rows), 'eligibleRows': len(originals),
            'excludedRows': excluded, 'distinctTemplates': len(templates),
            'repeatedTemplateRows': len(events)-len(templates),
            'originalJsonBytes': len(original_bytes),
            'candidateJsonBytes': len(compact_bytes),
            'logicalDifferenceBytes': len(original_bytes)-len(compact_bytes),
            'roundtripVerified': True, 'physicalBytesFreed': None,
            'readOnly': True, 'scope': 'offline-bounded-json-not-postgres-allocation'}


def _self_test():
    import unittest

    class Tests(unittest.TestCase):
        def test_repetition(self):
            rows = [('v1', 'display:5m', t, t, {'checkedAt': t,
                     'status': 'unavailable', 'reason': 'missing', 'metrics': {}})
                    for t in range(100)]
            result = benchmark(rows)
            self.assertEqual(result['repeatedTemplateRows'], 99)
            self.assertGreater(result['logicalDifferenceBytes'], 0)
            self.assertTrue(result['roundtripVerified'])
            self.assertIsNone(result['physicalBytesFreed'])

        def test_different_scopes_versions_and_bodies(self):
            rows = [('v1', 'a', 1, 2, {'checkedAt': 3, 'metrics': {'x': 1}}),
                    ('v1', 'b', 1, 2, {'checkedAt': 3, 'metrics': {'x': 1}}),
                    ('v2', 'a', 1, 2, {'checkedAt': 3, 'metrics': {'x': 1}}),
                    ('v1', 'a', 1, 2, {'checkedAt': 3, 'metrics': {'x': 2}})]
            self.assertEqual(benchmark(rows)['distinctTemplates'], 4)

        def test_clocks_remain_independent(self):
            rows = [('v1', 'a', 1, 2, {'checkedAt': 3.5, 'at': 1}),
                    ('v1', 'a', 4, 5, {'checkedAt': 6, 'at': 1})]
            result = benchmark(rows)
            self.assertEqual(result['distinctTemplates'], 1)
            self.assertTrue(result['roundtripVerified'])

        def test_varying_source_clock_and_missing_at(self):
            rows = [('v1', 'display:5m', t, t+1, {'checkedAt': t+2,
                     'at': t+3, 'status': 'unavailable', 'metrics': {}})
                    for t in range(100)]
            rows += [('v1', 'display:5m', 101, 102, {'checkedAt': 103,
                       'status': 'unavailable', 'metrics': {}})]
            result = benchmark(rows)
            self.assertEqual(result['distinctTemplates'], 1)
            self.assertEqual(result['eligibleRows'], 101)
            self.assertTrue(result['roundtripVerified'])
            self.assertGreater(result['logicalDifferenceBytes'], 0)

        def test_non_numeric_at_not_factored(self):
            rows = [('v1', 'a', 1, 2, {'checkedAt': 3, 'at': None}),
                    ('v1', 'a', 4, 5, {'checkedAt': 6}),
                    ('v1', 'a', 7, 8, {'checkedAt': 9, 'at': 'unknown'})]
            result = benchmark(rows)
            self.assertEqual(result['distinctTemplates'], 3)
            self.assertTrue(result['roundtripVerified'])

        def test_cold_and_invalid(self):
            rows = [('v1', 'a', 1, 2, {'_bobColdMetricV2': ['x', 0]}),
                    ('v1', 'a', 1, 2, {'checkedAt': float('nan')}),
                    ('v1', 'a', 1, 2, {'checkedAt': 2, 'x': 'x'*MAX_BYTES})]
            self.assertEqual(benchmark(rows)['excludedRows'], 3)

        def test_bound(self):
            with self.assertRaises(ValueError):
                benchmark([None]*(MAX_ROWS+1))

    return unittest.TextTestRunner(verbosity=2).run(
        unittest.defaultTestLoader.loadTestsFromTestCase(Tests)).wasSuccessful()


if __name__ == '__main__':
    raise SystemExit(0 if _self_test() else 1)
