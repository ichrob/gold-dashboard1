import copy
import unittest
from unittest.mock import patch
import background_push as b
import trade_exit_quality as x
import trade_protection_observation as o
from test_trade_exit_quality import market, settings, BASE
from test_trade_protection_observation import product, raw, NOW

def observed(p,price,at,previous=None):
    return o.evidence(p,o.validated_pair(p,raw(p,price,at),at),previous,at)

class GainV2(unittest.TestCase):
    def test_broad_native_trend_and_symmetric_tighter_model(self):
        for side,p,opposite in [('LONG',115,'SHORT'),('SHORT',85,'LONG')]:
            t=settings(side)['trade']
            aligned=x.assess(t,market(p,short=side,long=side,side=side),None,BASE)
            against=x.assess(t,market(p,short=opposite,long=opposite,side=side),None,BASE)
            self.assertEqual(aligned['trendProtection'],'aligned-trend')
            self.assertEqual(against['trendProtection'],'broad-opposition')
            self.assertLessEqual(against['bufferGold'],aligned['bufferGold'])
            self.assertFalse(against['brokerVerified'])
            m=market(p,short=opposite,long=opposite,side=side)
            m['tradeTrendEvidence']['frames']['30m']['derivedFrom']='15m'
            self.assertEqual(x.assess(t,m,None,BASE)['trendProtection'],'short-opposition')

    def test_observed_product_early_material_drop_and_dedupe(self):
        p=product();peak=observed(p,10,NOW)
        current=observed(p,8,NOW+30000,peak)
        broad={'status':'observed-model-only','trendProtection':'broad-opposition'}
        self.assertEqual(x.product_urgency(current,peak,broad,NOW+30000),'material-observed-giveback')
        self.assertIsNone(x.product_urgency(current,peak,{'status':'observed-model-only','trendProtection':'aligned-trend'},NOW+30000))
        marked={**current,'urgentPeakAt':current['peakAt']}
        nextrow=observed(p,7,NOW+60000,marked)
        self.assertIsNone(x.product_urgency(nextrow,marked,broad,NOW+60000))
        self.assertIsNone(x.product_urgency(current,peak,broad,NOW+121000))
        self.assertIsNone(x.product_urgency(current,{**peak,'source':'foreign'},broad,NOW+30000))
        self.assertIsNone(x.product_urgency(current,{**peak,'lastObservedAt':current['dataAt']},broad,NOW+30000))

    def test_crossed_gross_entry_even_without_gold_analysis(self):
        p=product();a=observed(p,7,NOW);c=observed(p,4.9,NOW+30000,a)
        self.assertEqual(x.product_urgency(c,a,None,NOW+30000),'gross-purchase-mark-crossed')
        self.assertFalse(c['brokerVerified']);self.assertIsNone(c['netProfit'])

    def test_spread_and_gap_filter(self):
        p=product();a=observed(p,10,NOW);c=observed(p,8,NOW+30000,a)
        broad={'status':'observed-model-only','trendProtection':'broad-opposition'}
        self.assertIsNone(x.product_urgency({**c,'ask':12},a,broad,NOW+30000))
        late=observed(p,8,NOW+240000,a)
        self.assertIsNone(x.product_urgency(late,a,broad,NOW+240000))

    def test_product_warning_uses_exact_observed_bid_without_gold(self):
        s=settings('LONG',with_product=True);p=s['trade']['product']
        at=BASE
        with patch.object(b,'trade_monitor_open',return_value=True):
            ready=market(115,at,short='LONG')
            ready['observedProductQuote']=o.validated_pair(p,raw(p,7,at),at)
            a,_=b.advance({},s,ready,False,True,now=at,log=False)
            missing={'ready':False,'priceFresh':False,'observedProductQuote':o.validated_pair(p,raw(p,4.9,at+30000),at+30000)}
            out,events=b.advance(a,s,missing,False,True,now=at+30000,log=False)
            warnings=[e for e in events if e['data']['eventKind']=='product-giveback']
            self.assertEqual(len(warnings),1)
            self.assertIn('4.9000',warnings[0]['body'])
            self.assertIn('Goldanalyse nicht aktuell',warnings[0]['body'])
            self.assertEqual(warnings[0]['data']['protectionUrgency'],'gross-purchase-mark-crossed')
            self.assertFalse(out['productProfitEvidence']['brokerVerified'])
            _,events=b.advance(out,s,missing,False,True,now=at+60000,log=False)
            self.assertNotIn('product-giveback',[e['data']['eventKind'] for e in events])

    def test_urgent_cooldown_only_on_fresh_broad_and_material_change(self):
        t=settings()['trade'];m=market(115,short='SHORT',long='SHORT');review=x.assess(t,m,None,BASE)
        self.assertTrue(x.urgent_stop(t,m,review,{},110,104,BASE))
        self.assertFalse(x.urgent_stop(t,m,review,{},108,104,BASE))
        self.assertFalse(x.urgent_stop(t,m,review,{'urgentStopBarAt':review['minuteCloseAt']},110,104,BASE))
        self.assertFalse(x.urgent_stop(t,m,review,{'urgentStopAt':BASE-30000},110,104,BASE))
        self.assertFalse(x.urgent_stop(t,m,{**review,'trendProtection':'short-opposition'},{},110,104,BASE))

    def test_priority_never_preempts_stop_hit(self):
        event=lambda k,**d:dict(title=k,body=k,data=dict(eventKind=k,kind='trade',**d))
        urgent=event('product-giveback',protectionUrgency='material-observed-giveback')
        self.assertEqual(b.compose_events([event('target'),urgent])['data']['eventKind'],'product-giveback')
        self.assertEqual(b.compose_events([urgent,event('stop-hit')])['data']['eventKind'],'stop-hit')
