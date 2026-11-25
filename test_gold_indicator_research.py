import unittest
from unittest.mock import patch
import gold_indicator_research as ind
from test_gold_intraday_research import bars


class IndicatorTest(unittest.TestCase):
    def test_prefix_causality(self):
        raw=bars(300)
        rows=ind.lab.normalize(raw)
        a=ind.indicators(rows)
        self.assertEqual(a[:230],ind.indicators(rows[:230]))
        self.assertIsNone(a[178]["tf_60"])
        self.assertEqual(a[179]["tf_60"],1)

    def test_gap_resets(self):
        raw=bars(300)
        for b in raw[220:]:
            b["openTime"]+=60000
        result=ind.indicators(ind.lab.normalize(raw))
        self.assertIsNone(result[220]["tf_5"])
        self.assertIsNone(result[220]["macd"])
        self.assertIsNone(result[220]["adx_dmi"])

    def test_accounting(self):
        with patch.object(ind.lab,"signal",return_value=1):
            report=ind.study(bars(900))
        self.assertGreater(report["candidates"],0)
        for g in report["indicators"].values():
            self.assertEqual(g["accepted"]["cases"]+g["rejected"]["cases"]+
                             g["unknown"]+g["missingOutcome"],report["candidates"])
        self.assertFalse(report["productNetValidated"])


if __name__=="__main__":
    unittest.main()
