import unittest
from unittest.mock import patch

import bob_long_history_mtf_study as m
from test_bob_long_history_segments import candles
import bob_long_history_segments as seg


def bar(t,o=100,h=101,l=99,c=100):
    return dict(openTime=t,open=o,high=h,low=l,close=c)


class MTFTests(unittest.TestCase):
    def test_frame_not_visible_before_close(self):
        rows=[bar(i*60000,100+i*.001,101+i*.001,99+i*.001,100+i*.001) for i in range(480)]
        f=m.frames(rows,60)
        self.assertTrue(all(v is None for v in f[:479]))
        self.assertEqual(f[479][2],480*60000)
        self.assertEqual(f,m.frames(rows+[bar(480*60000)],60)[:480])

    def test_partial_first_bucket_not_accepted(self):
        rows=[bar(i*60000) for i in range(1,481)]
        self.assertIsNone(m.frames(rows,60)[-1])

    def test_stop_before_target_and_adverse_open(self):
        p=(100,1,1,0)
        self.assertEqual(m.exit_on_bar(p,bar(0,100,103,98)),(99,"stop"))
        self.assertEqual(m.exit_on_bar(p,bar(0,97,100,96,98)),(97,"stop"))

    def test_cost_in_initial_risk(self):
        self.assertAlmostEqual(m.sized_return(100,99,1,1,2),-.0025)
        self.assertLess(m.sized_return(100,97,1,1,2),-.0025)

    def test_next_open_and_gap(self):
        s=m.Variant()
        t=8*60*60000
        f=(1,1,t)
        s.step(bar(t),1,f,f,True)
        self.assertIsNone(s.pos)
        s.step(bar(t+60000,102,102.2,101.9,102),0,f,f,True)
        self.assertEqual(s.pos[0],102)
        s.gap(bar(t+10*60000,98,99,97,98))
        self.assertEqual(s.gap_exits,1)
        self.assertEqual(s.entries,1)
        self.assertEqual(s.report()["closedTrades"],1)

    def test_pending_entry_cancelled_on_gap(self):
        s=m.Variant()
        t=8*60*60000
        s.step(bar(t),1,(1,1,t),(1,1,t),True)
        s.gap(bar(t+120000))
        self.assertEqual(s.cancelled_gap_entries,1)
        self.assertEqual(s.entries,0)

    def test_trend_gate_and_daily_cap(self):
        t=8*60*60000
        s=m.Variant()
        s.step(bar(t),1,(1,1,t),(-1,1,t),True)
        self.assertIsNone(s.pending)
        s.day=t//(1440*60000)
        s.day_entries=3
        s.step(bar(t),1,(1,1,t),(1,1,t),True)
        self.assertIsNone(s.pending)
        self.assertEqual(s.rejected["daily_cap"],1)

    def test_cost_gate(self):
        t=8*60*60000
        s=m.Variant()
        s.step(bar(t),1,(1,.01,t),(1,.01,t),True)
        self.assertEqual(s.rejected["cost_gate"],1)
        self.assertIsNone(s.pending)

    def test_end_position_reported_not_silently_dropped(self):
        s=m.Variant()
        s.pos=(100,1,1,0)
        s.entries=1
        self.assertTrue(s.report()["unresolvedPosition"])
        self.assertEqual(s.report()["closedTrades"],0)

    def test_holdout_not_scored_and_render_guard(self):
        start=seg.STAGES["validation"][1]
        r=m.score(candles(start,500))
        self.assertEqual(r["counts"]["validation"]["bars"],0)
        self.assertFalse(r["holdoutScored"])
        with patch.dict("os.environ",{"RENDER":"true"}):
            with self.assertRaisesRegex(ValueError,"external executor"):
                m.score([])


if __name__=="__main__":
    unittest.main()
