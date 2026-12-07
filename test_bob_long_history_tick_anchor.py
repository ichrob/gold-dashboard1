import unittest
from unittest.mock import patch

import bob_long_history_tick_anchor as a
import bob_long_history_segments as s
from test_bob_long_history_segments import candles


def row(t,p=100,ticks=1):
    return dict(openTime=t,high=p+1,low=p-1,close=p,ticks=ticks)


class TickAnchorTests(unittest.TestCase):
    def test_weighted_vs_equal_and_prefix(self):
        rows=[row(i*60000) for i in range(29)]+[row(29*60000,110,10)]
        x=a.anchors(rows)
        self.assertTrue(all(v is None for v in x[:-1]))
        self.assertAlmostEqual(x[-1][0],(2900+1100)/39)
        self.assertAlmostEqual(x[-1][1],(2900+110)/30)
        self.assertEqual(x,a.anchors(rows+[row(30*60000,1000,100)])[:30])

    def test_zero_ticks_reset_both(self):
        rows=[row(i*60000) for i in range(30)]+[row(30*60000,100,0)]
        self.assertIsNotNone(a.anchors(rows)[29])
        self.assertIsNone(a.anchors(rows)[30])
        self.assertIsNone(a.anchors(rows+[row(31*60000)])[31])

    def test_gap_and_day_reset(self):
        rows=[row(i*60000) for i in range(30)]
        self.assertIsNone(a.anchors(rows+[row(31*60000)])[30])
        rows=[row(a.DAY-30*60000+i*60000) for i in range(30)]
        self.assertIsNone(a.anchors(rows+[row(a.DAY)])[30])

    def test_invalid_tick_count(self):
        with self.assertRaises(ValueError):
            a.anchors([row(0,ticks=-1)])

    def test_gap_not_missing_trading_minutes(self):
        inv=a.GapInventory()
        for t,n in ((0,1),(60000,0),(240000,1)):
            inv.add(t,n)
        r=inv.report()
        self.assertEqual(r["observedBars"],3)
        self.assertEqual(r["unobservedWallClockMinutes"],2)
        self.assertEqual(r["gapLengthCounts"],{"2-5":1})
        self.assertEqual(r["zeroTickBars"],1)
        self.assertIsNone(r["missingTradingMinutes"])
        self.assertFalse(r["independentCalendarVerified"])
        with self.assertRaises(ValueError):
            inv.add(240000,1)

    def test_holdout_rejected(self):
        start=s.STAGES["validation"][1]
        with self.assertRaisesRegex(ValueError,"holdout"):
            a.score(dict(x,ticks=1) for x in candles(start,31))

    def test_research_not_true_vwap(self):
        start=s.STAGES["development"][0]
        r=a.score(dict(x,ticks=1) for x in candles(start,600))
        self.assertEqual(r["counts"]["development"]["bars"],600)
        self.assertFalse(r["trueVWAPValidated"])
        self.assertFalse(r["holdoutScored"])
        self.assertFalse(r["productionApproved"])

    def test_render_refusal(self):
        with patch.dict("os.environ",{"RENDER":"true"}):
            with self.assertRaisesRegex(ValueError,"external executor"):
                a.score([])


if __name__=="__main__":
    unittest.main()
