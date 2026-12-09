import hashlib
import os
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest.mock import patch

import bob_sepaul_development_pilot as p


class PilotTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.z=Path(self.temp.name)/"test.zip"

    def run_fixture(self,stamps,*,bad=False):
        header=",".join(p.HEADER)+"\n"
        data="".join(t+",1900,1901,1899,1900,10,0,0\n" for t in stamps)
        if bad:
            data=data.replace(",1901,",",1890,")
        with zipfile.ZipFile(self.z,"w") as z:
            z.writestr("xauusd_m1.csv",header+data)
        sha=hashlib.sha256(self.z.read_bytes()).hexdigest()
        with self.z.open("rb") as f:
            return p.inspect(f,sha,self.z.stat().st_size,len(stamps),stamps[0],stamps[-1])

    def test_sample_and_gap(self):
        stamps=["2022-01-03 00:00:00","2022-01-03 00:02:00","2022-01-08 00:00:00"]
        sample,proof=self.run_fixture(stamps)
        self.assertEqual(len(sample),2)
        self.assertEqual(proof["observedGapTransitions"],2)
        self.assertFalse(proof["fullHistoryAccepted"])
        self.assertFalse(proof["independentCalendarVerified"])

    def test_bad_ohlc(self):
        with self.assertRaisesRegex(ValueError,"OHLC"):
            self.run_fixture(["2022-01-03 00:00:00"],bad=True)

    def test_duplicate(self):
        with self.assertRaisesRegex(ValueError,"non-increasing"):
            self.run_fixture(["2022-01-03 00:00:00"]*2)

    def test_render(self):
        with patch.dict(os.environ,{"RENDER":"true"}):
            with self.assertRaisesRegex(ValueError,"external executor"):
                self.run_fixture(["2022-01-03 00:00:00"])


if __name__=="__main__":
    unittest.main()
