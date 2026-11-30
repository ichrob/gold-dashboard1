import copy
import unittest

import cloudflare_candle_history_receipt as h
from test_cloudflare_candle_delta import candles, KEY, NOW

def sample():
    bars = candles(2)
    return [dict(source_key=KEY, open_time=bar["openTime"],
                 fingerprint=str(i+1)*64, payload=bar,
                 recorded_at="2026-11-29T20:15:30.123456Z")
            for i,bar in enumerate(bars)]

class HistoricalReceiptTests(unittest.TestCase):
    def test_exact_source_identity_and_timestamp(self):
        rows=sample()
        revised=copy.deepcopy(rows[0])
        revised["fingerprint"]="f"*64
        revised["payload"]["high"]+=1
        rows.insert(1,revised)
        expected=h.receipt(rows,now=NOW)
        self.assertEqual(expected["count"],3)
        self.assertEqual(h.verify_page(expected,copy.deepcopy(rows),now=NOW),
                         expected["last"])
        for change in ("recorded_at","fingerprint","payload"):
            wrong=copy.deepcopy(rows)
            if change=="recorded_at":
                wrong[0][change]="2026-11-29T20:15:30.123457Z"
            elif change=="fingerprint":
                wrong[0][change]="a"*64
            else:
                wrong[0][change]["close"]+=1
            with self.assertRaises(ValueError):
                h.verify_page(expected,wrong,now=NOW)

    def test_missing_duplicate_and_out_of_order_rows(self):
        rows=sample()
        expected=h.receipt(rows,now=NOW)
        for wrong in (rows[:1],rows[::-1],[rows[0],rows[0]]):
            with self.assertRaises(ValueError):
                h.verify_page(expected,wrong,now=NOW)
        first=h.receipt(rows[:1],now=NOW)
        second=h.receipt(rows[1:],now=NOW,after=first["last"])
        self.assertEqual(second["count"],1)
        with self.assertRaises(ValueError):
            h.receipt(rows,now=NOW,after=first["last"])

    def test_invalid_metadata_and_provenance(self):
        for field,value in (("recorded_at","2026-11-29T20:15:30Z"),
                            ("open_time",1),("fingerprint","unknown"),
                            ("source_key","unknown")):
            rows=sample()
            rows[0][field]=value
            with self.assertRaises(ValueError):
                h.receipt(rows,now=NOW)
        rows=sample()
        rows[0]["payload"]["estimated"]=True
        with self.assertRaises(ValueError):
            h.receipt(rows,now=NOW)
