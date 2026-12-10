import unittest
from render_memory import iso, summarize


def series(*samples):
    return dict(unit="bytes", labels=[{"field":"resource", "value":"db"}],
                values=[{"timestamp":iso(i*60), "value":v} for i,v in samples])


def payload(usage, limit):
    return dict(resourceId="db", metrics=[dict(type="memory_usage", data=usage),
                                          dict(type="memory_limit", data=limit)])


def report(p, end=4):
    return summarize(p, "db", iso(0), iso(end*60))


class MemoryTests(unittest.TestCase):
    def test_out_of_order_streams_restart_and_boundary(self):
        u=[series((3,25)),series((0,80),(1,60))]
        l=[series((0,100),(1,100),(2,100)),series((2,100)),series((3,100))]
        r=report(payload(u,l))
        self.assertEqual((r["paired"],r["expected"],r["ambiguous"],r["missing"]),(3,4,[iso(120)],[]))
        self.assertEqual([(s["minutes"],s["median_pct"],s["at_or_above_80"],s["in_40_to_60"]) for s in r["segments"]],[(2,70,1,1),(1,25,0,0)])
        self.assertEqual(r,report(payload(list(reversed(u)),list(reversed(l)))))

    def test_consecutive_threshold_and_target_share_per_segment(self):
        u = [series((0,40),(1,60),(2,80),(3,81),(4,79),(5,90),(7,85),(8,86))]
        l = [series(*[(i,100) for i in range(9)])]
        r = report(payload(u,l), 9)
        self.assertEqual(r["missing"], [iso(360)])
        self.assertEqual([(s["at_or_above_80"],s["longest_at_or_above_80_minutes"],
                           s["in_40_to_60"],s["in_40_to_60_pct"]) for s in r["segments"]],
                         [(3,2,2,33.3333),(2,2,0,0.0)])

    def test_series_change_breaks_streak_even_without_a_gap(self):
        r = report(payload([series((0,80),(1,82)),series((2,86))],
                           [series((0,100),(1,100),(2,100))]),3)
        self.assertEqual([s["longest_at_or_above_80_minutes"] for s in r["segments"]],[2,1])

    def test_limit_change_and_missing_sample_split(self):
        r=report(payload([series((0,0),(1,50),(3,60))],[series((0,100),(1,200),(3,200))]))
        self.assertEqual(r["missing"],[iso(120)])
        self.assertEqual([s["median_pct"] for s in r["segments"]],[0,25,30])

    def test_adjacent_series_separate_without_time_gap(self):
        r=report(payload([series((0,80)),series((1,50))],[series((0,100),(1,100))]),2)
        self.assertEqual([s["minutes"] for s in r["segments"]],[1,1])

    def test_duplicate_in_same_series_even_if_equal(self):
        r=report(payload([series((0,40),(0,40))],[series((0,100))]),1)
        self.assertEqual((r["segments"],r["ambiguous"]),([],[iso(0)]))

    def test_invalid_resource_scope_unit_and_values(self):
        for mode in ("resource","label","unit","zero","boolean","nan","duplicate","missing"):
            p=payload([series((0,20))],[series((0,100))])
            s=p["metrics"][1]["data"][0]
            if mode=="resource":p["resourceId"]="other"
            elif mode=="label":s["labels"][0]["value"]="other"
            elif mode=="unit":s["unit"]="percent"
            elif mode=="zero":s["values"][0]["value"]=0
            elif mode=="boolean":s["values"][0]["value"]=True
            elif mode=="nan":s["values"][0]["value"]=float("nan")
            elif mode=="duplicate":p["metrics"].append(p["metrics"][0])
            else:p["metrics"].pop()
            with self.subTest(mode=mode),self.assertRaises(ValueError):report(p)

    def test_exclusive_end_and_invalid_window(self):
        p=payload([series((0,40),(1,60))],[series((0,100),(1,100))])
        self.assertEqual(report(p,1)["segments"][0]["in_40_to_60"],1)
        for lo,hi in [(iso(0),iso(0)),(iso(0),iso(8*86400)),(iso(1),iso(60)),("1970-01-01T00:00:00",iso(60))]:
            with self.assertRaises(ValueError):summarize(p,"db",lo,hi)
