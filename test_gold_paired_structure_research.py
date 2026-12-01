import unittest
from unittest.mock import patch
import gold_paired_structure_research as research
import gold_intraday_research as lab


def rows(n=2400):
    return [dict(openTime=i*lab.MINUTE,open=3600.,high=3601.,low=3599.,close=3600.)
            for i in range(n)]


class PairedStructureTest(unittest.TestCase):
    def test_identical_windows_and_observed_close(self):
        r=rows()
        with patch.object(lab,"signal",return_value=1):
            out=research.study(r,[None]*len(r))
        self.assertGreater(out["cases"],0)
        self.assertLessEqual(out["cases"],research.MAX_CASES)
        self.assertFalse(out["liveBaselineReplicated"])
        self.assertFalse(out["productNetValidated"])
        self.assertEqual({x["cases"] for x in out["arms"].values()},{out["cases"]})
        self.assertTrue(all(x["meanGrossReferenceMovePct"]==0 for x in out["arms"].values()))

    def test_short_and_long_observed_not_ideal(self):
        for side in (1,-1):
            levels=(3600-side*2,3600+side*4)
            result=research.outcome([dict(close=3600-side*3)],3600,side,levels)
            self.assertEqual(result["reason"],"stop")
            self.assertAlmostEqual(result["move"],-3/3600*100)

    def test_no_signal_no_result(self):
        r=rows()
        with patch.object(lab,"signal",return_value=0):
            out=research.study(r,[None]*len(r))
        self.assertEqual(out["status"],"insufficient_paired_cases")
        self.assertIsNone(out["arms"]["structure1m"]["meanGrossReferenceMovePct"])

    def test_missing_clock_rejects_pairs(self):
        r=rows()
        for i,b in enumerate(r):
            b["openTime"]=i*2*lab.MINUTE
        with patch.object(lab,"signal",return_value=-1):
            out=research.study(r,[None]*len(r))
        self.assertEqual(out["cases"],0)
        self.assertGreater(out["skippedGaps"],0)

if __name__=="__main__":
    unittest.main()
