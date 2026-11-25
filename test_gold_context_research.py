import unittest
import gold_context_research as c
from test_gold_intraday_research import bars


def row(t,v,available=None):
    return dict(asset="DXY",observedAt=t,availableAt=t if available is None else available,
                value=v,observed=True,revised=False,source="synthetic")


class ContextTest(unittest.TestCase):
    def test_no_future_publication(self):
        series={"DXY":[row(0,100),row(60000,101,120000)]}
        p,e=c.prepare_context(series,[])
        self.assertIsNone(c.at_time(p,e,119999)[0]["DXY"])
        self.assertEqual(c.at_time(p,e,120000)[0]["DXY"],1)
        self.assertIsNone(c.at_time(p,e,120000+30*60000)[0]["DXY"])

    def test_event_publication(self):
        event=dict(id="example",kind="CPI",releaseAt=60000,availableAt=120000,
                   source="synthetic",observed=True,revised=False)
        p,e=c.prepare_context({},[event])
        self.assertEqual(c.at_time(p,e,119999)[1],[])
        self.assertEqual(c.at_time(p,e,120000)[1],["CPI"])
        self.assertEqual(c.at_time(p,e,40*60000)[1],[])

    def test_invalid_metadata(self):
        for change in ({"revised":True},{"observed":False},{"availableAt":-1},
                       {"estimated":True},{"asset":"OTHER"}):
            r=row(0,100)
            r.update(change)
            with self.assertRaises(ValueError):
                c.prepare_context({"DXY":[r]},[])

    def test_no_context_is_unknown(self):
        p,e=c.prepare_context({},[])
        self.assertTrue(all(v is None for v in c.at_time(p,e,0)[0].values()))
        report=c.study(bars(100),{},[])
        self.assertEqual(report["status"],"insufficient_evidence")
        self.assertFalse(report["productNetValidated"])


if __name__=="__main__":
    unittest.main()
