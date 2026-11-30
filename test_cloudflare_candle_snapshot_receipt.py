import copy
import json
import unittest

from cloudflare_candle_history_bundle import pack
from cloudflare_candle_snapshot_receipt import SnapshotReceipt, verify_snapshot
from test_cloudflare_candle_history_receipt import sample
from test_cloudflare_candle_delta import NOW

class SnapshotReceiptTests(unittest.TestCase):
    def setUp(self):
        self.rows = sample()
        source = SnapshotReceipt("isolated-source-snapshot", now=NOW)
        source.add(self.rows)
        self.expected = json.loads(json.dumps(source.result()))
        first = pack(self.rows[:1], now=NOW)
        second = pack(self.rows[1:], now=NOW,
                      after=first[0]["sourceReceipt"]["last"])
        self.pages = [first, second]

    def test_full_snapshot_independent_of_page_size(self):
        for pages in (self.pages, [pack(self.rows, now=NOW)]):
            self.assertEqual(json.loads(json.dumps(verify_snapshot(
                self.expected, iter(pages), now=NOW))), self.expected)

    def test_missing_duplicate_or_wrong_order_fail(self):
        for pages in ([], self.pages[:1], self.pages[1:], self.pages[::-1],
                      self.pages + self.pages[:1]):
            with self.assertRaises(ValueError):
                verify_snapshot(self.expected, iter(pages), now=NOW)

    def test_valid_individual_page_cannot_mask_modified_source(self):
        changed = copy.deepcopy(self.rows)
        changed[-1]["recorded_at"] = "2026-11-29T20:15:30.123457Z"
        page = pack(changed, now=NOW)
        with self.assertRaises(ValueError):
            verify_snapshot(self.expected, [page], now=NOW)
