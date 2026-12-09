import unittest
from unittest.mock import patch
import os

import bob_long_history_bob_reference as ref
import bob_long_history_segments as segments


def bar(t,p=1900):
    return dict(openTime=t,open=p,high=p+1,low=p-1,close=p,
                instrument="XAU/USD",source=ref.source.SOURCE,isOpen=False,estimated=False)


class ReferenceTests(unittest.TestCase):
    def test_aligned_completed_bars_only(self):
        f=ref.Frame(5)
        for i in range(4):
            self.assertFalse(f.add(bar(i*60000)))
        self.assertTrue(f.add(bar(4*60000,1903)))
        self.assertEqual(f.bars[-1]["close"],1903)
        self.assertEqual(f.bars[-1]["openTime"],0)
        self.assertEqual(f.closed_at,300000)

    def test_partial_and_gap_never_completed(self):
        f=ref.Frame(5)
        for i in (0,1,3,4):
            self.assertFalse(f.add(bar(i*60000)))
        self.assertEqual(f.completed,0)
        for i in range(5,10):
            f.add(bar(i*60000))
        self.assertEqual(f.completed,1)

    def test_200_bar_warmup_and_stale_frame(self):
        f=ref.Frame(5)
        with patch.object(ref.original,"tf_score",side_effect=lambda x:("LONG",len(x)>=200)):
            for i in range(1000):
                f.add(bar(i*60000))
            self.assertTrue(f.available(1000*60000))
            self.assertFalse(f.available(1005*60000))

    def test_mtf_direction_and_freshness(self):
        from types import SimpleNamespace
        frames={n:SimpleNamespace(direction="LONG",available=lambda _:True) for n in ref.FRAMES}
        self.assertEqual(ref.rule(frames,0)[0],1)
        frames[5].direction="NEUTRAL"
        self.assertEqual(ref.rule(frames,0)[0],0)
        frames[5].available=lambda _:False
        self.assertEqual(ref.rule(frames,0),(0,"incomplete_or_stale_mtf"))

    def test_bounded_frame_retention(self):
        f=ref.Frame(5)
        with patch.object(ref.original,"tf_score",return_value=("LONG",True)):
            for i in range(1500):
                f.add(bar(i*60000))
        self.assertEqual(len(f.bars),220)
        self.assertEqual(f.completed,300)

    def test_next_open_uses_frozen_original_stop(self):
        a=ref.Account()
        t=8*60*60000
        from types import SimpleNamespace
        f={5:SimpleNamespace(bars=[bar(0)]*220)}
        a.advance(bar(t),f,(1,"directional_partial_rule"))
        self.assertIsNone(a.pos)
        with patch.object(ref.original,"stop_target",return_value=(1890.,1920.)) as stop:
            a.advance(bar(t+60000),f,None)
            self.assertEqual(stop.call_args.args[1],1900)
        self.assertEqual(a.entries,1)
        self.assertEqual(a.pos[1],10.)
        a.gap(bar(t+5*60000,1880))
        self.assertEqual(a.gap_exits,1)

    def test_no_holdout_or_render(self):
        with self.assertRaisesRegex(ValueError,"holdout"):
            ref.score([bar(segments.STAGES["validation"][1])])
        with patch.dict(os.environ,{"RENDER":"true"}):
            with self.assertRaisesRegex(ValueError,"external"):
                ref.score([])

    def test_partial_not_live(self):
        start=segments.STAGES["development"][0]
        r=ref.score(bar(start+i*60000) for i in range(500))
        self.assertEqual(r["counts"]["development"],500)
        self.assertTrue(r["originalPartialBacktestRule"])
        self.assertFalse(r["exactLiveBobBaselineValidated"])
        self.assertFalse(r["productionApproved"])
        self.assertFalse(r["holdoutScored"])


if __name__=="__main__":
    unittest.main()
