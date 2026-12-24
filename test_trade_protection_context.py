import copy
import unittest
from unittest.mock import patch
from test_trade_protection_observation import NOW, product, raw, iso
import background_push as b
import trade_protection_observation as o
import trade_protection_context as c

SOURCE='biquote · XAU/USD Broker/MT5'
BASE=NOW-NOW%1800000

def candles(step, direction, count=3, end=BASE):
    close_values=[100+i*(1 if direction=='LONG' else -1) for i in range(count)]
    return [dict(source=SOURCE,instrument='XAU/USD',openTime=end-(count-i)*step,
        isOpen=False,providerIsOpen=False,open=v,high=v+1,low=v-1,close=v)
        for i,v in enumerate(close_values)]

def scenario(short='SHORT',long='LONG',native=True):
    rows={tf:candles(step,short if tf in ('1m','5m') else long,6 if tf=='15m' else 3)
          for tf,step in c.STEPS.items() if native or tf!='30m'}
    return {'history':{'bars_by_tf':rows}}

class ContextTests(unittest.TestCase):
    def test_two_short_frames_against_two_long_frames(self):
        out=c.trend(scenario(), 'LONG', BASE)
        self.assertEqual(out['phase'],'possible-pullback')
        self.assertFalse(out['reversalConfirmed']);self.assertFalse(out['affectsApproval'])
        self.assertEqual(c.trend(scenario('SHORT','SHORT'),'LONG',BASE)['phase'],
                         'broad-opposition-not-confirmed-reversal')
        self.assertEqual(c.trend(scenario('LONG','LONG'),'LONG',BASE)['phase'],'aligned-closes')
    def test_exact_pairs_and_missing_candles(self):
        bundle=scenario(native=False)
        out=c.trend(bundle,'LONG',BASE)
        self.assertEqual(out['frames']['30m']['derivedFrom'],'15m')
        bundle['history']['bars_by_tf']['15m'][2]['estimated']=True
        self.assertFalse(c.trend(bundle,'LONG',BASE)['frames']['30m']['available'])
    def test_partial_pair_preserves_last_complete_thirty(self):
        bundle=scenario(native=False)
        bundle['history']['bars_by_tf']['15m']=candles(900000,'LONG',7,BASE+900000)
        for tf in ('1m','5m'):bundle['history']['bars_by_tf'][tf]=candles(c.STEPS[tf],'SHORT',3,BASE+900000)
        out=c.trend(bundle,'LONG',BASE+900000)
        self.assertEqual(out['frames']['30m']['closeAt'],BASE)
        self.assertEqual(out['phase'],'possible-pullback')
    def test_native_contradiction_and_stale_not_recreated(self):
        for mutation in ({'source':'unknown'},{'providerIsOpen':True},{'estimated':True},{'openTime':BASE-999}):
            bundle=scenario()
            bundle['history']['bars_by_tf']['30m'][-1].update(mutation)
            self.assertFalse(c.trend(bundle,'LONG',BASE)['frames']['30m']['available'])
        self.assertEqual(c.trend(scenario(),'LONG',BASE+61000)['phase'],'insufficient-evidence')

class CostTests(unittest.TestCase):
    def snapshot(self,currency='CHF'):
        p=product(currency=currency)
        return dict(active=True,product=p,purchaseIdentity=o.identity(p),purchase=dict(
            totalCHF=11,feesCHF=1,source='Vom Nutzer bestätigte DEGIRO-Ausführung'))
    def quote(self,snapshot,price=7,at=NOW,previous=None):
        p=snapshot['product']
        return o.evidence(p,o.validated_pair(p,raw(p,price,at),at),previous,at)
    def test_native_chf_and_spread_not_double_deducted(self):
        s=self.snapshot();q=self.quote(s)
        e=c.acquisition_view(s,q,{},None,NOW)
        self.assertEqual(e['beforeSaleCostsCHF'],3)
        self.assertAlmostEqual(e['spreadCHF'],.2)
        self.assertEqual(e['breakEvenBeforeSaleCostsProduct'],5.5)
        self.assertIsNone(e['netProfitCHF']);self.assertFalse(e['brokerVerified'])
        q2=self.quote(s,6,NOW+30000,q)
        v=c.acquisition_view(s,q2,{},e,NOW+30000)
        self.assertEqual(v['peakBeforeSaleCostsCHF'],3)
        self.assertEqual(v['givebackBeforeSaleCostsCHF'],2)
        stale=c.acquisition_view(s,{}, {},v,NOW+120000)
        stale=c.preserve_acquisition_peak(stale,v,s)
        self.assertIsNone(stale['beforeSaleCostsCHF'])
        self.assertEqual(stale['peakBeforeSaleCostsCHF'],3)
    def test_eur_uses_current_co_timed_fx_and_actual_buy_total(self):
        s=self.snapshot('EUR');q=self.quote(s)
        market={'fxByCurrency':{'EUR':{'rate':.9,'fetchedAt':iso(NOW)},'CHF':{'rate':.81,'fetchedAt':iso(NOW)}}}
        e=c.acquisition_view(s,q,market,None,NOW)
        self.assertAlmostEqual(e['beforeSaleCostsCHF'],1.6)
        self.assertAlmostEqual(e['breakEvenBeforeSaleCostsProduct'],11/1.8)
        self.assertIsNone(e['netProfitCHF'])
        market['fxByCurrency']['EUR']['fetchedAt']=iso(NOW-91000)
        self.assertIsNone(c.acquisition_view(s,q,market,e,NOW)['beforeSaleCostsCHF'])
    def test_missing_or_inconsistent_purchase(self):
        s=self.snapshot();q=self.quote(s)
        s['purchase']['totalCHF']=15
        self.assertEqual(c.acquisition_view(s,q,{},None,NOW)['status'],'purchase-cost-conflict')
        s['purchase'].pop('source')
        self.assertIsNone(c.acquisition_view(s,q,{},None,NOW)['beforeSaleCostsCHF'])
        s=self.snapshot();s['purchaseIdentity']=None
        self.assertIsNone(c.acquisition_view(s,self.quote(s),{},None,NOW)['beforeSaleCostsCHF'])

class GivebackTests(unittest.TestCase):
    def test_distinct_original_observations_only(self):
        p=product()
        def next_state(price,at,old=None):
            return o.evidence(p,o.validated_pair(p,raw(p,price,at),at),old,at)
        high=next_state(8,NOW)
        # Regular 120s quote poll, including a stale observation between polls.
        stale=o.evidence(p,None,high,NOW+100000)
        low=next_state(7.5,NOW+120000,stale)
        self.assertFalse(low['givebackAlert']);self.assertEqual(low['declines'],1)
        repeat=next_state(7.5,NOW+120000,low)
        self.assertFalse(repeat['givebackAlert']);self.assertEqual(repeat['declines'],1)
        stale=o.evidence(p,None,repeat,NOW+220000)
        alert=next_state(7,NOW+240000,stale)
        self.assertTrue(alert['givebackAlert']);self.assertEqual(alert['declines'],2)
        self.assertFalse(next_state(6.5,NOW+360000,alert)['givebackAlert'])
        self.assertFalse(next_state(8.5,NOW+480000,alert)['givebackAlert'])
    def test_large_gap_resets_sequence(self):
        p=product()
        a=o.evidence(p,o.validated_pair(p,raw(p,8),NOW),None,NOW)
        b=o.evidence(p,o.validated_pair(p,raw(p,7,NOW+120000),NOW+120000),a,NOW+120000)
        c1=o.evidence(p,o.validated_pair(p,raw(p,6,NOW+600000),NOW+600000),b,NOW+600000)
        self.assertFalse(c1['givebackAlert']);self.assertEqual(c1['declines'],0)
    def test_crossed_entry_after_positive_peak(self):
        p=product()
        first=o.evidence(p,o.validated_pair(p,raw(p,6,NOW),NOW),None,NOW)
        next1=o.evidence(p,o.validated_pair(p,raw(p,4,NOW+120000),NOW+120000),first,NOW+120000)
        self.assertTrue(next1['givebackAlert']);self.assertFalse(next1['brokerVerified'])

    def test_background_integration_plans_once_does_not_change_stop(self):
        p=product()
        settings=b.config({'trade':dict(active=True,tradeId='fixture-v2',dir='SHORT',
            entry=100,stop=110,target=80,initialRisk=10,instrument='XAU/USD',product=p)})
        state={}
        with patch.object(b,'trade_monitor_open',return_value=True):
            for i,price in enumerate((8,7,6,5.8)):
                at=NOW+i*120000
                q=o.validated_pair(p,raw(p,price,at),at)
                market=dict(ready=True,priceFresh=True,price=100,dataAt=at,observedProductQuote=q)
                state,events=b.advance(state,settings,market,False,True,now=at,log=False)
                self.assertEqual('product-giveback' in [e['data']['eventKind'] for e in events],i==2)
                self.assertEqual(state['trade']['stop'],110)

class CachedStopTests(unittest.TestCase):
    def fixture(self):
        p=product()
        return p,[dict(positions=[dict(isin=p['isin'],currency='EUR',units='2')],
            journal={'orders':dict(code='READ_OK',checkedAt=iso(NOW),rows=[
                dict(isin=p['isin'],securityCurrency='EUR',currency='EUR',type='SELL',
                     status='ACCEPTED',orderType='STOP',stop='5.2',placedQuantity='2',
                     quantity='0',canceledQuantity='0')])})]
    def test_exact_cached_stop_never_current_broker_proof(self):
        p,a=self.fixture()
        result=c.cached_stop_review(p,5.5,a,NOW)
        self.assertEqual(result['status'],'cached-unverified-stop-comparison')
        self.assertAlmostEqual(result['difference'],-.3)
        self.assertFalse(result['activeStopVerified']);self.assertIsNone(result['originalStatusAt'])
    def test_quantity_side_and_order_ambiguities_rejected(self):
        for change in (dict(quantity='1'),dict(canceledQuantity=None),dict(type='BUY'),
                       dict(status='CANCELED'),dict(currency='CHF')):
            p,a=self.fixture();a[0]['journal']['orders']['rows'][0].update(change)
            self.assertIsNone(c.cached_stop_review(p,5.5,a,NOW)['cachedStop'])
        p,a=self.fixture();a[0]['journal']['orders']['rows']*=2
        self.assertIsNone(c.cached_stop_review(p,5.5,a,NOW)['cachedStop'])
        p,a=self.fixture();self.assertIsNone(c.cached_stop_review(p,5.5,a,NOW+21600001)['cachedStop'])

if __name__=='__main__':unittest.main()
