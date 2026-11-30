import copy
import json
import unittest

import cloudflare_candle_history_bundle as b
from test_cloudflare_candle_history_receipt import sample
from test_cloudflare_candle_delta import NOW

class HistoryBundleTests(unittest.TestCase):
    def test_deterministic_roundtrip_and_ordered_pages(self):
        rows = sample()
        manifest, data = b.pack(rows, now=NOW)
        self.assertEqual((manifest, data), b.pack(copy.deepcopy(rows), now=NOW))
        self.assertEqual(b.restore(manifest, data, now=NOW), rows)
        stored_manifest = json.loads(json.dumps(manifest))
        self.assertEqual(b.restore(stored_manifest, data, now=NOW), rows)
        first, _ = b.pack(rows[:1], now=NOW)
        cursor = first["sourceReceipt"]["last"]
        second, compressed = b.pack(rows[1:], now=NOW, after=cursor)
        self.assertEqual(b.restore(second, compressed, now=NOW, after=cursor), rows[1:])

    def test_corruption_wrong_receipt_wrong_length_fail_closed(self):
        manifest, data = b.pack(sample(), now=NOW)
        with self.assertRaises(ValueError):
            b.restore(manifest, data[:-1], now=NOW)
        for field in ("key", "compressedSha256", "compressedBytes",
                      "uncompressedBytes"):
            wrong = copy.deepcopy(manifest)
            wrong[field] = 1
            with self.assertRaises(ValueError):
                b.restore(wrong, data, now=NOW)
        wrong = copy.deepcopy(manifest)
        wrong["sourceReceipt"]["count"] += 1
        with self.assertRaises(ValueError):
            b.restore(wrong, data, now=NOW)
        with self.assertRaises(ValueError):
            b.pack([], now=NOW)
