import unittest
from unittest.mock import patch
import gold_research_center as center
from test_gold_intraday_research import bars


class ResearchCenterTest(unittest.TestCase):
    def test_small_input(self):
        report=center.run(bars(2000))
        self.assertEqual(report["status"],"insufficient_data")
        self.assertEqual(report["requiredBars"],2400)
        self.assertFalse(report["storageWritten"])
        self.assertFalse(report["liveRuleChanged"])

    def test_combined_report(self):
        raw=bars(2400)
        report=center.run(raw)
        self.assertEqual(report["status"],"descriptive_only")
        for key in ("strategies","walkForward","opportunities","leverageProxy",
                    "marketContext","findings"):
            self.assertIn(key,report)
        self.assertEqual(report["strategies"]["no_trade"]["holdout"]["netPct"],0)
        self.assertFalse(report["productNetValidated"])
        self.assertLessEqual(len(center.canonical(report)),center.MAX_REPORT_BYTES)
        self.assertEqual(report,center.run(raw))
        changed=[dict(b) for b in raw]
        changed[-1]["close"]+=.001
        self.assertNotEqual(report["evidence"]["sha256"],
                            center.run(changed)["evidence"]["sha256"])

    def test_gap_window_is_not_invented(self):
        raw=bars(2400)
        for row in raw[1620:]:
            row["openTime"]+=1440*60000
        rows=center.lab.normalize(raw)
        f=center.lab.features(rows)
        with patch.object(center.lab,"signal",side_effect=lambda name,i,*a,**k:
                          1 if i==1600 else 0):
            windows=center._windows(rows,f)
        result=center.product.compare_fixed_windows(raw,windows)
        self.assertEqual(result["unknownWindows"],1)
        self.assertTrue(all(a["trades"]==0 for a in result["arms"]))

    def test_archive_does_not_extend_data(self):
        import candle_reliability as archive
        with patch.object(archive,"_ROWS",{"biquote/1m":[]}), patch.object(
                archive,"validated",return_value=[]) as validate:
            report=center.from_existing_archive(now=100000)
        validate.assert_called_once_with("biquote/1m",[],now=100000)
        self.assertEqual(report["status"],"insufficient_data")
        self.assertEqual(report["evidence"]["bars"],0)


if __name__=="__main__":
    unittest.main()
