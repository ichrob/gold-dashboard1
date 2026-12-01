import unittest
from datetime import datetime, timezone

import background_push as b


class ProductProfitGapTests(unittest.TestCase):
    def fixture(self, side='SHORT'):
        sign=1 if side=='LONG' else -1
        now=int(datetime(2026,11,27,15,0,tzinfo=timezone.utc).timestamp()*1000)
        model=dict(isin='DE000FB1KRE4', direction=side, simpleSpotTurbo=True,
                   referenceConfirmed=True, currency='EUR', bid=5.,
                   goldReference=3600., fxReference=1., fxScenario=1.,
                   ratio=.1, strike=3600-sign*100, ko=3600-sign*100,
                   entry=5., quantity=1, source='fixture', referenceAt='fixture')
        settings=b.config(dict(trade=dict(active=True,tradeId='gap',instrument='XAU/USD',
            dir=side,entry=3600.,stop=3600-sign*40,initialRisk=40.,
            target=3600+sign*80,product=model)))
        market=dict(ready=True,priceFresh=True,price=3600+sign*10,dataAt=now,
                    direction=side,mtf=side,score=50,atr=3,
                    fxByCurrency={'EUR':dict(rate=1.,fetchedAt=datetime.fromtimestamp(now/1000,timezone.utc).isoformat())})
        return settings,market,now

    def test_warn_before_one_gold_r_both_directions(self):
        for side in ('LONG','SHORT'):
            settings,market,now=self.fixture(side)
            state,events=b.advance({},settings,market,False,True,now=now,log=False)
            found=[e for e in events if e['data']['eventKind']=='product-profit-gap']
            self.assertEqual(len(found),1)
            self.assertIn('Brutto aktuell +1.00 EUR',found[0]['body'])
            self.assertIn('am Modellstop -4.00 EUR',found[0]['body'])
            self.assertEqual(state['trade']['stop'],settings['trade']['stop'])
            self.assertEqual(state['trade']['stage'],0)
            state,events=b.advance(state,settings,market,False,True,now=now+1000,log=False)
            self.assertNotIn('product-profit-gap',[e['data']['eventKind'] for e in events])

    def test_no_warning_with_stale_fx(self):
        settings,market,now=self.fixture()
        market['fxByCurrency']['EUR']['fetchedAt']='2026-11-26T15:00:00Z'
        _,events=b.advance({},settings,market,False,True,now=now,log=False)
        self.assertNotIn('product-profit-gap',[e['data']['eventKind'] for e in events])

    def test_no_warning_if_model_stop_already_protects_gross_profit(self):
        settings,market,now=self.fixture()
        settings['trade']['stop']=3595.
        _,events=b.advance({},settings,market,False,True,now=now,log=False)
        self.assertNotIn('product-profit-gap',[e['data']['eventKind'] for e in events])

    def test_no_warning_for_missing_model_price(self):
        settings,market,now=self.fixture()
        model=dict(settings['trade']['product'],fxDelayed=False)
        self.assertIsNone(b.product_profit_gap(model,3500.,3700.))

if __name__=='__main__':
    unittest.main()
