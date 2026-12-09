import unittest
from datetime import datetime,timezone
from unittest.mock import patch
import bob_long_history_bls_response as n


def fixture(t,missing=()):
    result={}
    for i in range(-30,196):
        if i in missing:
            continue
        p=1900 if i<0 else 1903
        result[t+i*60000]=dict(openTime=t+i*60000,open=p,high=p+.2,low=p-.2,close=p,
                                instrument="XAU/USD",source=n.source.SOURCE,isOpen=False,estimated=False)
    return result


class NewsTests(unittest.TestCase):
    def test_calendar_and_dst(self):
        es=n.events()
        self.assertEqual(len(es),72)
        self.assertEqual(len({e["scheduledAt"] for e in es}),72)
        lookup={e["localDate"]:e for e in es}
        for day,hour in (("2022-01-07",13),("2022-04-01",12),("2024-03-12",12),("2024-11-13",13)):
            dt=datetime.fromtimestamp(lookup[day]["scheduledAt"]/1000,timezone.utc)
            self.assertEqual((dt.hour,dt.minute),(hour,30))

    def test_causality_and_latency(self):
        t=n.events()[0]["scheduledAt"]
        window=fixture(t)
        s,reason=n.decide(window,t,5)
        self.assertIsNone(reason)
        self.assertEqual(s[0],1)
        self.assertEqual(s[2],t+6*60000)
        window[t+6*60000]["close"]=999
        self.assertEqual(n.decide(window,t,5)[0],s)

    def test_missing_reaction_or_entry(self):
        t=n.events()[0]["scheduledAt"]
        self.assertEqual(n.trade(fixture(t,missing=(2,)),t,5)["status"],"missing_pre_or_reaction")
        self.assertEqual(n.trade(fixture(t,missing=(6,)),t,5)["status"],"missing_entry")

    def test_later_gap_is_not_silent_exclusion(self):
        t=n.events()[0]["scheduledAt"]
        r=n.trade(fixture(t,missing=(10,)),t,5)
        self.assertEqual(r["status"],"closed")
        self.assertEqual(r["reason"],"gap_reopen_proxy")
        self.assertEqual(r["exitBarAt"],t+11*60000)

    def test_unresolved_position_explicit(self):
        t=n.events()[0]["scheduledAt"]
        w={k:v for k,v in fixture(t).items() if k<=t+6*60000}
        self.assertEqual(n.trade(w,t,5)["status"],"unresolved_after_entry")

    def test_same_input_paired_costs(self):
        e=n.events()[0]
        r=n.score(iter(fixture(e["scheduledAt"]).values()),[e])
        arms=r["development"][e["kind"]]
        self.assertEqual(len(arms),4)
        for arm in arms.values():
            self.assertEqual(arm["events"],1)
            self.assertEqual(arm["status"],{"closed":1})
            self.assertEqual(arm["costResults"]["1"]["trades"],1)

    def test_holdout_rejected(self):
        t=n.segments.STAGES["validation"][1]
        with self.assertRaisesRegex(ValueError,"holdout"):
            n.collect([dict(openTime=t)],[n.events()[0]])

    def test_render_rejected(self):
        with patch.dict("os.environ",{"RENDER":"1"}):
            with self.assertRaisesRegex(ValueError,"external"):
                n.collect([],[n.events()[0]])


if __name__=="__main__":
    unittest.main()
