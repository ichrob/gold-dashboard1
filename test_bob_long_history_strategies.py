import unittest
from unittest.mock import patch

import bob_long_history_strategies as x


def feature(**kw):
    r=dict(trend=1,gap=.2,mom=.5,atr=1.,hi=101.,lo=99.)
    r.update(kw)
    return r


class ExtraTests(unittest.TestCase):
    def setUp(self):
        self.f=[feature() for _ in range(22)]
        self.r=[dict(close=100.) for _ in range(22)]

    def test_pullback_long(self):
        self.f[20]=feature(gap=-.3)
        self.assertEqual(x.signal("trend_pullback",21,self.r,self.f),1)

    def test_pullback_short(self):
        self.f[20]=feature(trend=-1,gap=.3)
        self.f[21]=feature(trend=-1,gap=-.4,mom=-.5)
        self.assertEqual(x.signal("trend_pullback",21,self.r,self.f),-1)

    def test_no_retracement_no_entry(self):
        self.assertEqual(x.signal("trend_pullback",21,self.r,self.f),0)

    def test_volatility_required(self):
        self.r[21]["close"]=102
        self.assertEqual(x.signal("volatility_breakout",21,self.r,self.f),0)
        self.f[21]["atr"]=1.3
        self.assertEqual(x.signal("volatility_breakout",21,self.r,self.f),1)
        self.r[21]["close"]=98
        self.assertEqual(x.signal("volatility_breakout",21,self.r,self.f),-1)

    def test_future_no_effect(self):
        self.f[20]=feature(gap=-.3)
        a=x.signal("trend_pullback",21,self.r,self.f)
        self.assertEqual(a,x.signal("trend_pullback",21,self.r+[dict(close=1e9)],self.f+[None]))

    def test_missing_prior_features_block(self):
        self.f[10]=None
        self.f[21]["atr"]=2
        self.r[21]["close"]=102
        self.assertEqual(x.signal("volatility_breakout",21,self.r,self.f),0)

    def test_original_outcome_and_no_overlap(self):
        with patch.object(x,"signal",return_value=1), patch.object(x.lab,"outcome",side_effect=lambda r,f,i,d,h,m,delay,cost: dict(end=i+10,signalAt=i)):
            result=x.evaluate([{}]*2500,[{}]*2500,200,240,"trend_pullback",hold=30)
        self.assertEqual([t["signalAt"] for t in result["tradeEvidence"]],[200])

    def test_unknown_parameters_rejected(self):
        with self.assertRaises(ValueError):
            x.evaluate([],[],0,0,"trend_pullback",hold=1)


if __name__=="__main__":
    unittest.main()
