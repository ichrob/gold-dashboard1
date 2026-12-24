import unittest
from datetime import datetime,timezone
from unittest.mock import patch,Mock
import copy
import background_push as b
import trade_holiday_review as h
import trade_protection_observation as o
from test_trade_protection_observation import NOW,product,raw,iso
import real_trade_journal as j

def holding(p,now=NOW):
    return dict(completeConnections=True,accounts=[dict(freshnessMode='realtime',
        positionsSourceAt=iso(now),positions=[dict(isin=p['isin'],currency=p['currency'],units=str(p['quantity']),
        issuerObservation=dict(isin=p['isin'],currency=p['currency'],identityVerified=True,
        ended=False,kind='issuer-bid-ask',source='BNP Paribas · Depotbeobachtung',
        bid='6',ask='6.1',bidAt=iso(now),askAt=iso(now)))])])

def settings(side='SHORT'):
    p=product(side)
    return b.config({'trade':dict(active=True,tradeId='fixture',dir=side,entry=100,
        stop=110 if side=='SHORT' else 90,target=80 if side=='SHORT' else 120,
        initialRisk=10,instrument='XAU/USD',product=p)})

class PortfolioTests(unittest.TestCase):
    def test_two_positions_independent_original_quotes_no_broker_proof(self):
        a=product();z={**product('LONG'),'isin':'DE000TEST124'}
        s=holding(a);s['accounts'][0]['positions']+=holding(z)['accounts'][0]['positions']
        for p in (a,z):
            q=h.existing_holding_pair(p,s,NOW)
            self.assertEqual(q['identity'],o.identity(p));self.assertFalse(q['brokerVerified'])
            self.assertFalse(q['executable'])
        s['accounts'][0]['positions'][1]['units']='99'
        self.assertIsNone(h.existing_holding_pair(z,s,NOW))
        self.assertIsNotNone(h.existing_holding_pair(a,s,NOW))
    def test_stale_ambiguous_and_chart_rejected(self):
        p=product()
        for change in ({'ended':True},{'kind':'issuer-chart'},{'bidAt':iso(NOW-91000)},
                       {'askAt':iso(NOW+1)},{'identityVerified':False}):
            s=holding(p);s['accounts'][0]['positions'][0]['issuerObservation'].update(change)
            self.assertIsNone(h.existing_holding_pair(p,s,NOW))
        s=holding(p);s['accounts']*=2
        self.assertIsNone(h.existing_holding_pair(p,s,NOW))
        s=holding(p,NOW-691000)
        self.assertIsNone(h.existing_holding_pair(p,s,NOW))
    def test_fallback_never_resets_dedicated_peak(self):
        s=settings();p=s['trade']['product']
        q=o.validated_pair(p,raw(p,8),NOW)
        m=dict(ready=True,priceFresh=True,price=100,dataAt=NOW,observedProductQuote=q)
        state,_=b.advance({},s,m,False,True,now=NOW,log=False)
        fallback=h.existing_holding_pair(p,holding(p,NOW+120000),NOW+120000)
        m.update(dataAt=NOW+120000,observedProductQuote=fallback)
        state,_=b.advance(state,s,m,False,True,now=NOW+120000,log=False)
        e=state['productProfitEvidence']
        self.assertEqual(e['peakGross'],6);self.assertIsNone(e['profitGross'])

class RestoreTests(unittest.TestCase):
    def test_pause_preserves_exact_peak_stop_target_and_marker(self):
        s=settings();p=s['trade']['product']
        q=o.validated_pair(p,raw(p,8),NOW)
        state,_=b.advance({},s,dict(ready=True,priceFresh=True,price=100,dataAt=NOW,observedProductQuote=q),
                          False,True,now=NOW,log=False)
        state['trade']['stop']=105
        state['productProfitEvidence']['warnedPeakAt']=NOW
        state['journalConnected']='fixture:v2'
        frozen=copy.deepcopy(state)
        result=h.pause_state({},state,s['trade'],NOW+86400000)
        self.assertEqual(state,frozen)
        self.assertEqual(result['trade']['stop'],105)
        self.assertEqual(result['productProfitEvidence']['peakGross'],6)
        self.assertEqual(result['productProfitEvidence']['warnedPeakAt'],NOW)
        self.assertIsNone(result['productProfitEvidence']['profitGross'])
        self.assertEqual(result['journalConnected'],'fixture:v2')
        self.assertIsNone(result.get('continuedCalculation'))
        self.assertFalse(result['tradePause']['currentQuoteVerified'])
    def test_foreign_trade_cannot_inherit_old_state(self):
        s=settings();old={'trade':s['trade']}
        self.assertEqual(h.pause_state({},old,{**s['trade'],'tradeId':'other'},NOW),{})
    def test_new_target_rearms_only_when_extended(self):
        for side in ('LONG','SHORT'):
            s=settings(side);first=s['trade']['target']
            market=dict(ready=True,priceFresh=True,price=first,dataAt=NOW)
            state,events=b.advance({},s,market,False,True,now=NOW,log=False)
            self.assertIn('target',[e['data']['eventKind'] for e in events])
            s2=copy.deepcopy(s);s2['trade']['target']=first+(5 if side=='LONG' else -5)
            market.update(price=s2['trade']['target'],dataAt=NOW+30000)
            state,events=b.advance(state,s2,market,False,True,now=NOW+30000,log=False)
            self.assertIn('target',[e['data']['eventKind'] for e in events])
            state,events=b.advance(state,s,market,False,True,now=NOW+60000,log=False)
            self.assertNotIn('target',[e['data']['eventKind'] for e in events])

class PartialDeliveryTests(unittest.TestCase):
    def message(self,at=NOW):
        return dict(title='fixture',body='stop',tag='fixture',data=dict(eventKind='stop-hit',kind='trade',dataAt=at,tradeId='fixture'))
    def test_only_same_original_event_is_deduped(self):
        m=self.message();key=h.group_key(m,[m]);groups={}
        h.remember_accepted(groups,key,NOW,NOW+180000)
        self.assertIn(key,h.accepted_groups({'partialPushAccepted':groups},NOW+30000))
        new=self.message(NOW+30000)
        self.assertNotEqual(key,h.group_key(new,[new]))
        self.assertEqual({},h.accepted_groups({'partialPushAccepted':groups},NOW+180000))
        self.assertIsNone(h.group_key(self.message(None),[self.message(None)]))
    def test_group_keeps_original_critical_clock_and_bounds(self):
        groups={}
        for i in range(12):
            key=h.group_key(self.message(NOW+i),[self.message(NOW+i)])
            h.remember_accepted(groups,key,NOW,NOW+180000)
        self.assertEqual(len(groups),8)

class ReviewTests(unittest.TestCase):
    def fixture(self):
        p=product(currency='CHF');ident=o.identity(p)
        s=dict(active=False,product=p,purchaseIdentity=ident,purchase=dict(totalCHF=11,feesCHF=1),
               settlement=dict(saleFeesCHF=.5,source='Zwei abgeglichene Original-Mailbelege, keine direkte DEGIRO-API'))
        rows=[]
        for i,bid in enumerate((6,7,6.5,6)):
            at=NOW+i*30000
            q=o.evidence(p,o.validated_pair(p,raw(p,bid,at),at),None,at)
            a=dict(status='estimated-before-sale-costs',series=[*ident,11,1,q['source']],
                quoteAt=at,beforeSaleCostsCHF=bid*2-11,breakEvenBeforeSaleCostsProduct=5.5)
            rows.append((datetime.fromtimestamp((at+1000)/1000,timezone.utc),
                         {'productProfitEvidence':q,'acquisitionEvidence':a}))
        return s,rows
    def test_historical_replay_marks_not_fills(self):
        s,rows=self.fixture()
        out=h.replay(rows,s)
        self.assertEqual(out['observations'],4)
        self.assertEqual(out['observedPeakCHF'],3)
        self.assertEqual(out['givebackObservedCHF'],2)
        self.assertEqual(out['scenarioMarkCHF'],.5)
        self.assertTrue(out['paperOnly']);self.assertFalse(out['executionVerified'])
    def test_missing_costs_and_mixed_series_not_inferred(self):
        s,rows=self.fixture()
        s['purchaseIdentity']=None
        self.assertEqual(h.replay(rows,s)['status'],'insufficient-original-observations')
        s,rows=self.fixture();rows[-1][1]['productProfitEvidence']['source']='changed'
        out=h.replay(rows,s)
        self.assertEqual(out['observations'],3) # conflicting field excluded, no made-up quote
        self.assertEqual(out['status'],'partial-observed-mark-comparison-only')
        self.assertEqual(out['excludedRows'],1)
        self.assertFalse(out['completeTimelineVerified'])
    def test_model_stop_gap_uses_cotimed_native_evidence(self):
        s,rows=self.fixture();a=rows[0][1]['acquisitionEvidence'];q=rows[0][1]['productProfitEvidence']
        point=dict(currency='CHF',spotAt=iso(NOW))
        result=h.stop_cost_gap(a,5.2,q,NOW,point)
        self.assertTrue(result['belowAcquisitionCost'])
        self.assertFalse(result['modelStopChanged']);self.assertFalse(result['saleCostsKnown'])
        self.assertEqual(h.stop_cost_gap(a,5.2,q,NOW,dict(currency='CHF',spotAt=iso(NOW-91000)))['status'],'insufficient-evidence')
    def test_active_trade_identity_conflict_rejected(self):
        s=settings();old={**s['trade']};now=copy.deepcopy(old);now['product']['quantity']=3
        conn=Mock();conn.execute.return_value.fetchone.return_value=(True,old)
        with self.assertRaises(ValueError):j.handle(conn,'write',{'trade':now})
        self.assertFalse(any('INSERT INTO bob_real_trades' in c.args[0] for c in conn.execute.call_args_list))

if __name__=='__main__':unittest.main()
