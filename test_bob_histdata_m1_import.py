import gzip
import hashlib
import json
import os
import tempfile
import unittest
import zipfile
from datetime import datetime,timezone
from pathlib import Path
from unittest.mock import patch

import bob_histdata_m1_import as imp
from bob_long_history_audit import audit


def utc(s):
    return int(datetime.fromisoformat(s).replace(tzinfo=timezone.utc).timestamp())*1000

def row(t):
    return (t+";1930.01;1931.2;1929.9;1930.11;0\n").encode()


class ImportTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.dir=Path(self.tmp.name)
        self.csv=self.dir/"DAT_ASCII_XAUUSD_M1_202307.csv"
        self.csv.write_bytes(row("20230703 000000")+row("20230703 000100"))
        self.out=self.dir/"gold.gz"
        self.start=utc("2023-07-03T05:00")
        self.end=self.start+120000

    def sha(self,p):
        return hashlib.sha256(p.read_bytes()).hexdigest()

    def run_import(self,paths=None):
        return imp.convert([(p,self.sha(p)) for p in (paths or [self.csv])],self.out,
                           start=self.start,end=self.end)

    def test_fixed_est_summer_and_winter(self):
        self.assertEqual(imp.convert_row(row("20230703 000000"),"202307")["openTime"],self.start)
        self.assertEqual(imp.convert_row(row("20230103 000000"),"202301")["openTime"],
                         utc("2023-01-03T05:00"))

    def test_import_and_independent_calendar(self):
        proof=self.run_import()
        rows=[json.loads(x) for x in gzip.open(self.out)]
        self.assertEqual(rows[0]["quoteSide"],"bid")
        self.assertEqual(rows[0]["sourceOHLC"][0],"1930.01")
        self.assertFalse(proof["calendarGenerated"])
        self.assertFalse(proof["fullHistoryAccepted"])
        self.assertEqual(proof["candleSha256"],self.sha(self.out))
        calendar=self.dir/"calendar.gz"
        calendar.write_bytes(gzip.compress(b"".join(str(t).encode()+b"\n" for t in
                                   (self.start,self.start+60000)),mtime=0))
        result=audit(self.out,calendar,candle_sha=self.sha(self.out),
                     calendar_sha=self.sha(calendar),source=imp.SOURCE,start=self.start,end=self.end)
        self.assertEqual(result["bars"],2)

    def test_zip_no_extraction(self):
        z=self.dir/"source.zip"
        with zipfile.ZipFile(z,"w") as archive:
            archive.writestr(self.csv.name,self.csv.read_bytes())
            archive.writestr("../other.txt","ignored")
        self.assertEqual(self.run_import([z])["bars"],2)
        self.assertFalse((self.dir.parent/"other.txt").exists())

    def test_bad_timestamp_and_period(self):
        for t in ("20230703 000001","20230230 000000","20230801 000000"):
            with self.assertRaises(ValueError):
                imp.convert_row(row(t),"202307")

    def test_wrong_hash(self):
        with self.assertRaisesRegex(ValueError,"SHA-256 mismatch"):
            imp.convert([(self.csv,"0"*64)],self.out,start=self.start,end=self.end)
        self.assertFalse(self.out.exists())

    def test_duplicate_atomic_failure(self):
        self.csv.write_bytes(row("20230703 000000")*2)
        with self.assertRaisesRegex(ValueError,"duplicate"):
            self.run_import()
        self.assertFalse(self.out.exists())

    def test_wrong_instrument(self):
        other=self.dir/"DAT_ASCII_EURUSD_M1_202307.csv"
        other.write_bytes(self.csv.read_bytes())
        with self.assertRaises(ValueError):
            self.run_import([other])
        self.assertFalse(self.out.exists())

    def test_invalid_prices(self):
        with self.assertRaises(ValueError):
            imp.convert_row(b"20230703 000000;1930;1929;1931;1930;0\n","202307")

    def test_no_overwrite(self):
        self.out.write_bytes(b"existing")
        with self.assertRaises(ValueError):
            self.run_import()
        self.assertEqual(self.out.read_bytes(),b"existing")

    def test_render_rejected(self):
        with patch.dict(os.environ,{"RENDER":"true"}):
            with self.assertRaisesRegex(ValueError,"external executor"):
                self.run_import()
        self.assertFalse(self.out.exists())

    def test_deterministic_compression(self):
        first=self.run_import()["candleSha256"]
        self.out.unlink()
        self.assertEqual(first,self.run_import()["candleSha256"])


if __name__ == "__main__":
    unittest.main()
