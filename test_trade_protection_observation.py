import unittest
from datetime import datetime,timezone
import copy
import background_push as b
import trade_protection_observation as o

NOW=1800000000000
def iso(ms):
    return datetime.fromtimestamp(ms/1000,timezone.utc).isoformat()

def product(side='SHORT',currency='EUR'):
    return dict(isin='DE000TEST123',direction=side,currency=currency,
                entry=5.,quantity=2,bid=5,goldReference=100,fxReference=.9,
                fxScenario=.9,ratio=.1,strike=150 if side=='SHORT' else 50,
                ko=150 if side=='SHORT' else 50,source='synthetic fixture',
                referenceAt=iso(NOW),simpleSpotTurbo=True,referenceConfirmed=True)

def raw(p, price=6., now=NOW):
    return dict(isin=p['isin'],currency=p['currency'],productVerified=True,
                found=True,marketOpen=True,priceKind='issuer-bid-ask',
                source='synthetic issuer',bid=price,ask=price+.1,bidAt=iso(now),
                askAt=iso(now),metadata=dict(status=1,direction=p['direction'],currency=p['currency']))

class NativeQuoteEvidence(unittest.TestCase):
    def test_long_short_and_native_currencies(self):
        for side in ('LONG','SHORT'):
            for currency in ('EUR','CHF'):
                p=product(side,currency);q=o.validated_pair(p,raw(p),NOW)
                self.assertEqual(q['identity'],o.identity(p))
                self.assertFalse(q['brokerVerified']);self.assertFalse(q['executable'])
                self.assertEqual(o.evidence(p,q,None,NOW)['profitGross'],2.)
    def test_chart_stale_mismatch_and_inactive_rejected(self):
        p=product();original=raw(p)
        for mutation in (dict(isin='other'),dict(currency='GBP'),
                         dict(priceKind='issuer-chart'),dict(delayed=True),
                         dict(productVerified=False),dict(sourceFailure='x'),
                         dict(bidAt=iso(NOW-91000)),dict(askAt=iso(NOW+1)),
                         dict(ask=1),dict(metadata={'status':2,'currency':'EUR','direction':'SHORT'})):
            self.assertIsNone(o.validated_pair(p,{**original,**mutation},NOW),mutation)
    def test_cache_exact_trade_identity_and_staleness(self):
        p=product();o.capture('fixture-a',p,raw(p),NOW)
        self.assertIsNotNone(o.read('fixture-a',p,NOW))
        self.assertIsNone(o.read('fixture-b',p,NOW))
        self.assertIsNone(o.read('fixture-a',{**p,'quantity':3},NOW))
        self.assertIsNone(o.read('fixture-a',p,NOW+91000))
    def test_observed_peak_giveback_and_no_net_without_costs(self):
        p=product()
        first=o.evidence(p,o.validated_pair(p,raw(p,6,NOW),NOW),None,NOW)
        second=o.evidence(p,o.validated_pair(p,raw(p,7,NOW+30000),NOW+30000),first,NOW+30000)
        state=o.evidence(p,o.validated_pair(p,raw(p,6.5,NOW+60000),NOW+60000),second,NOW+60000)
        self.assertEqual(state['peakGross'],4)
        self.assertEqual(state['profitGross'],3)
        self.assertEqual(state['givebackGross'],1)
        self.assertIsNone(state['netProfit']);self.assertIsNone(state['netPeak'])
        self.assertFalse(state['modelStopChanged'])
    def test_gap_does_not_make_old_quote_current(self):
        p=product();q=o.validated_pair(p,raw(p),NOW)
        first=o.evidence(p,q,None,NOW)
        stale=o.evidence(p,q,first,NOW+91000)
        self.assertIsNone(stale['dataAt']);self.assertIsNone(stale['profitGross'])
        self.assertEqual(stale['peakGross'],2);self.assertEqual(stale['peakAt'],NOW)
        older={**q,'dataAt':NOW-1000,'bid':7,'ask':7.1}
        self.assertEqual(o.evidence(p,older,stale,NOW+1)['status'],'conflicting-or-older-original-clock')
    def test_position_change_and_source_change_reset_peak(self):
        p=product();first=o.evidence(p,o.validated_pair(p,raw(p,8),NOW),None,NOW)
        next_q=o.validated_pair(p,{**raw(p,6,NOW+30000),'source':'second issuer'},NOW+30000)
        self.assertEqual(o.evidence(p,next_q,first,NOW+30000)['peakGross'],2)
        self.assertIsNone(o.evidence({**p,'quantity':3},None,first,NOW+30000)['peakGross'])
    def test_live_advance_is_read_only_and_quote_gap_does_not_block_gold_stop(self):
        p=product()
        settings=b.config({'trade':dict(active=True,tradeId='profit-observe',dir='SHORT',
            entry=100,stop=110,target=80,initialRisk=10,instrument='XAU/USD',product=p)})
        original=copy.deepcopy(settings)
        pair=o.validated_pair(p,raw(p,6),NOW)
        market=dict(ready=True,priceFresh=True,price=95,dataAt=NOW,observedProductQuote=pair)
        state,_=b.advance({},settings,market,False,True,now=NOW,log=False)
        self.assertEqual(settings,original)
        self.assertEqual(state['productProfitEvidence']['profitGross'],2)
        self.assertIsNone(state['productProfitEvidence']['netProfit'])
        self.assertEqual(state['trade']['stop'],110)
        state,events=b.advance(state,settings,dict(ready=True,priceFresh=True,price=111,dataAt=NOW+30000),
                              False,True,now=NOW+30000,log=False)
        self.assertIn('stop-hit',[e['data']['eventKind'] for e in events])
        self.assertEqual(state['productProfitEvidence']['status'],'awaiting-current-original-quote')
        self.assertIsNone(state['productProfitEvidence']['profitGross'])

if __name__=='__main__':unittest.main()
