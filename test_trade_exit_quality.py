import copy
import unittest
from datetime import datetime,timezone
from unittest.mock import patch
import background_push as b
import trade_exit_quality as x
import trade_protection_context as c
import trade_holiday_review as h
import test_trade_protection_context as context_tests
import test_trade_holiday_review as holiday_tests
from test_trade_protection_observation import NOW, product, raw, iso
import trade_protection_observation as o

BASE=context_tests.BASE

def settings(side='LONG',with_product=False):
    t=dict(active=True,tradeId='fixture',dir=side,entry=100,
           stop=90 if side=='LONG' else 110,target=140 if side=='LONG' else 60,
           initialRisk=10,instrument='XAU/USD')
    if with_product:t['product']=product(side)
    return b.config({'trade':t})


def market(p, at=BASE, short='SHORT', long='LONG', side='LONG'):
    # Use aligned real-frame fixtures, with original closed 1m and 5m clocks.
    end_1=at-at%60000;end_5=at-at%300000;end_15=at-at%900000;end_30=at-at%1800000
    ends={'1m':end_1,'5m':end_5,'15m':end_15,'30m':end_30}
    rows={tf:context_tests.candles(step,short if tf in ('1m','5m') else long,end=ends[tf])
          for tf,step in c.STEPS.items()}
    e=c.trend({'history':{'bars_by_tf':rows}},side,at)
    return dict(ready=True,priceFresh=True,price=p,dataAt=at,tradeTrendEvidence=e,
                direction=side,baseDirection=side,mtf=side,score=80 if side=='LONG' else 20)

class ExitQualityTests(unittest.TestCase):
    def test_range_from_existing_closed_originals(self):
        m=market(106)
        f=m['tradeTrendEvidence']['frames']['5m']
        self.assertEqual(f['meanTrueRangeGold'],2)
        self.assertEqual(f['trueRangeCount'],2)
        self.assertEqual(f['closeAt'],BASE)
    def test_side_symmetry_model_stop_only(self):
        for side,p,short,long in [('LONG',106,'SHORT','LONG'),('SHORT',94,'LONG','SHORT')]:
            t=settings(side)['trade'];m=market(p,short=short,long=long,side=side)
            r=x.assess(t,m,None,BASE)
            self.assertTrue(r['earlyOpposition'])
            self.assertFalse(r['brokerVerified'])
            self.assertFalse(r['reversalConfirmed'])
            self.assertAlmostEqual(r['candidateGoldStop'],103.5 if side=='LONG' else 96.5)
            self.assertEqual(r['bufferGold'],2.5)
    def test_dynamic_range_widens_and_stop_never_crosses_price(self):
        t=settings()['trade'];m=market(115,short='LONG')
        normal=x.assess(t,m,None,BASE)
        m['tradeTrendEvidence']['frames']['5m']['meanTrueRangeGold']=6
        wide=x.assess(t,m,None,BASE)
        self.assertGreater(wide['bufferGold'],normal['bufferGold'])
        self.assertLess(wide['candidateGoldStop'],normal['candidateGoldStop'])
        self.assertLess(normal['candidateGoldStop'],m['price'])
        self.assertGreater(normal['candidateGoldStop'],t['entry'])
    def test_missing_and_conflicting_clocks_fail_closed(self):
        t=settings()['trade'];base=market(106)
        changes=[{'priceFresh':False},{'ready':False},{'dataAt':BASE-61000},{'dataAt':BASE+1}]
        for change in changes:
            self.assertIsNone(x.assess(t,{**base,**change},None,BASE).get('candidateGoldStop'))
        for tf,change in [('1m',{'source':'foreign'}),('5m',{'closeAt':BASE-300001}),
                          ('5m',{'derivedFrom':'15m'}),('5m',{'trueRangeCount':1}),
                          ('5m',{'meanTrueRangeGold':float('nan')})]:
            m=copy.deepcopy(base);m['tradeTrendEvidence']['frames'][tf].update(change)
            self.assertFalse(x.assess(t,m,None,BASE)['earlyOpposition'])
        a=x.assess(t,base,None,BASE)
        self.assertFalse(x.assess(t,{**base,'price':107},a,BASE)['earlyOpposition'])
    def test_continuity_gap_and_trade_identity_reset_peak(self):
        t=settings()['trade'];a=x.assess(t,market(120),None,BASE)
        within=x.assess(t,market(112,BASE+30000),a,BASE+30000)
        self.assertEqual(within['favorableGold'],120)
        self.assertLess(within['candidateGoldStop'],112)
        later=x.assess(t,market(112,BASE+240000),a,BASE+240000)
        self.assertEqual(later['favorableGold'],112)
        other=x.assess({**t,'tradeId':'other'},market(112,BASE+30000),a,BASE+30000)
        self.assertEqual(other['favorableGold'],112)
    def test_background_integrated_earlier_warning_and_ratchet(self):
        s=settings()
        with patch.object(b,'trade_monitor_open',return_value=True):
            a,events=b.advance({},s,market(106),False,True,now=BASE,log=False)
            hints=[e for e in events if e['data']['eventKind']=='profit-weak']
            self.assertEqual(len(hints),1)
            self.assertTrue(hints[0]['data']['comparisonOnly'])
            self.assertEqual(hints[0]['data']['signalBarAt'],BASE)
            self.assertGreater(a['trade']['stop'],100)
            self.assertTrue(a['exitProtectionEvidence']['modelStopChanged'])
            bstate,events=b.advance(a,s,market(108,BASE+30000),False,True,now=BASE+30000,log=False)
            self.assertNotIn('profit-weak',[e['data']['eventKind'] for e in events])
            self.assertGreaterEqual(bstate['trade']['stop'],a['trade']['stop'])
            cstate,events=b.advance(bstate,s,market(106,BASE+60000),False,True,now=BASE+60000,log=False)
            self.assertGreaterEqual(cstate['trade']['stop'],bstate['trade']['stop'])
    def test_real_product_model_and_missing_quote_stay_distinct(self):
        s=settings('LONG',with_product=True)
        m=market(106)
        with patch.object(b,'trade_monitor_open',return_value=True):
            a,events=b.advance({},s,m,False,True,now=BASE,log=False)
        self.assertTrue(a['exitProtectionEvidence']['modelStopChanged'])
        self.assertIsNone(a['productProfitEvidence']['profitGross'])
        self.assertFalse(a['exitProtectionEvidence']['brokerVerified'])
        self.assertIn('profit-weak',[e['data']['eventKind'] for e in events])
    def test_adaptive_does_not_override_more_protective_stop_or_closed_market(self):
        s=settings()
        with patch.object(b,'trade_monitor_open',return_value=True):
            a,_=b.advance({},s,{**market(110),'suggestedStop':109},False,True,now=BASE,log=False)
            self.assertEqual(a['trade']['stop'],109)
            self.assertFalse(a['exitProtectionEvidence']['modelStopChanged'])
        with patch.object(b,'trade_monitor_open',return_value=False):
            a,events=b.advance({},s,market(106),False,True,now=BASE,log=False)
            self.assertNotIn('profit-weak',[e['data']['eventKind'] for e in events])
            self.assertFalse(a['exitProtectionEvidence']['earlyOpposition'])
    def test_stale_state_removed_even_when_no_current_quote(self):
        s=settings()
        with patch.object(b,'trade_monitor_open',return_value=True):
            a,_=b.advance({},s,market(106),False,True,now=BASE,log=False)
            v,_=b.advance(a,s,{**market(106),'priceFresh':False},False,True,now=BASE+61000,log=False)
            self.assertIsNone(v.get('exitProtectionEvidence'))
            self.assertGreaterEqual(v['trade']['stop'],a['trade']['stop'])

class CostAndReplayTests(unittest.TestCase):
    def test_cost_breakdown_no_double_deduction(self):
        t=context_tests.CostTests();s=t.snapshot();q=t.quote(s)
        a=c.acquisition_view(s,q,{},None,NOW)
        self.assertEqual(a['acquisitionTotalCHF'],11)
        self.assertEqual(a['acquisitionFeesCHF'],1)
        self.assertEqual(a['indicativeBidProceedsCHF'],14)
        self.assertEqual(a['beforeSaleCostsCHF'],3)
        self.assertTrue(a['spreadAlreadyInBid']);self.assertTrue(a['acquisitionFeesAlreadyInTotal'])
        self.assertEqual(a['exitFeeBudgetBeforeLossCHF'],3)
        self.assertIsNone(a['exitFeesCHF']);self.assertIsNone(a['netProfitCHF'])
    def test_fx_clock_provenance_missing_stale_and_explicit(self):
        t=context_tests.CostTests();s=t.snapshot('EUR');q=t.quote(s)
        market={'fxByCurrency':{'EUR':{'rate':.9,'fetchedAt':iso(NOW)},'CHF':{'rate':.81,'fetchedAt':iso(NOW)}}}
        a=c.acquisition_view(s,q,market,None,NOW)
        self.assertFalse(a['fxOriginalClockVerified'])
        for row in market['fxByCurrency'].values():row['sourceAt']=iso(NOW)
        a=c.acquisition_view(s,q,market,None,NOW)
        self.assertTrue(a['fxOriginalClockVerified'])
        market['fxByCurrency']['CHF']['sourceAt']=iso(NOW-91000)
        a=c.acquisition_view(s,q,market,None,NOW)
        self.assertEqual(a['status'],'missing-co-timed-fx')
    def fixture(self):
        s,rows=holiday_tests.ReviewTests().fixture()
        s['tradeId']='fixture'
        return s,rows
    def event(self,s,rows,idx,kind='profit-weak',change=None):
        q=rows[idx][1]['productProfitEvidence']
        event=dict(kind='trade',tradeId=s['tradeId'],eventKind=kind,generatedAt=q['dataAt']+500)
        if change:event.update(change)
        rows[idx][1]['recommendations']=[dict(data=event)]
    def test_ranking_same_observed_marks_ties_no_fills(self):
        s,rows=self.fixture()
        result=h.replay(rows,s)
        ranking=result['observedRanking']
        self.assertEqual(result['rankingStatus'],'bounded-observed-marks-only')
        self.assertEqual(ranking[0]['rule'],'giveback-25pct-of-observed-positive-peak')
        self.assertEqual(ranking[0]['markBeforeSaleCostsCHF'],2)
        self.assertTrue(all(x['rank']==2 for x in ranking[1:]))
        self.assertFalse(result['winnerConfirmed'])
        self.assertTrue(all(x['netProfitCHF'] is None and x['hypotheticalFill'] is None for x in result['strategyComparisons']))
        best=next(x for x in result['strategyComparisons'] if x['rule']==ranking[0]['rule'])
        self.assertEqual(best['retrospectiveSaleFeeScenarioCHF'],1.5)
    def test_ranking_withheld_for_excluded_rows_and_gap(self):
        s,rows=self.fixture();rows[-1][1]['acquisitionEvidence']['status']='unverified'
        out=h.replay(rows,s);self.assertEqual(out['observedRanking'],[])
        self.assertEqual(out['rankingStatus'],'excluded-observations-no-ranking')
        s,rows=self.fixture()
        q=rows[-1][1]['productProfitEvidence'];q['dataAt']+=300000
        rows[-1][1]['acquisitionEvidence']['quoteAt']=q['dataAt']
        rows[-1]=(datetime.fromtimestamp((q['dataAt']+1000)/1000,timezone.utc),rows[-1][1])
        out=h.replay(rows,s);self.assertEqual(out['status'],'original-observation-gap')
        self.assertEqual(out['observedRanking'],[])
    def test_timing_from_exact_first_advisory_not_counterfactual_fill(self):
        s,rows=self.fixture();self.event(s,rows,0)
        self.event(s,rows,2,'reversal')
        result=h.replay(rows,s)['recommendationTiming']
        self.assertEqual(result['eventKind'],'profit-weak')
        self.assertEqual(result['referenceMarkBeforeSaleCostsCHF'],1)
        self.assertEqual(result['possibleEarlierExitCostCHF'],2)
        self.assertEqual(result['priorGivebackCHF'],0)
        self.assertFalse(result['tooEarlyConfirmed']);self.assertFalse(result['tooLateConfirmed'])
        s,rows=self.fixture();self.event(s,rows,2)
        result=h.replay(rows,s)['recommendationTiming']
        self.assertEqual(result['priorGivebackCHF'],1)
        self.assertEqual(result['possibleFurtherLossCHF'],1)
    def test_conflicting_original_clock_refuses_comparison(self):
        s,rows=self.fixture()
        duplicate=copy.deepcopy(rows[0])
        duplicate[1]['productProfitEvidence']['bid']+=.2
        rows.append(duplicate)
        r=h.replay(rows,s)
        self.assertEqual(r['status'],'conflicting-original-quotes')
        self.assertEqual(r['observedRanking'],[])
    def test_existing_journal_persists_evidence_and_grouped_event(self):
        import json
        from unittest.mock import Mock
        import real_trade_journal as j
        s=settings()
        conn=Mock()
        conn.execute.return_value.fetchall.return_value=[('fixture',s,{},s['trade'])]
        with patch.object(j.time,'time',return_value=BASE/1000),patch.object(b,'trade_monitor_open',return_value=True),patch.object(b,'analyze',return_value=market(106)),patch.object(j.product_trade_history,'append'),patch.object(j.product_trade_history,'calculate',return_value=None),patch.object(j,'event') as event:
            ids,pending=j.observe(conn,{})
        self.assertEqual(ids,{'fixture'})
        self.assertEqual(pending,[])
        saved=json.loads(conn.execute.call_args.args[1][0])
        self.assertTrue(saved['exitProtectionEvidence']['modelStopChanged'])
        payload=event.call_args.args[3]
        self.assertEqual(event.call_args.args[2],'observation')
        self.assertTrue(payload['exitProtectionEvidence']['earlyOpposition'])
        self.assertIn('profit-weak',[e['data']['eventKind'] for e in payload['recommendations']])
        self.assertIn('Nur protokolliert',payload['delivery'])
    def test_unchanged_frame_not_duplicated_in_append_only_review(self):
        import json
        from unittest.mock import Mock
        import real_trade_journal as j
        s=settings()
        with patch.object(b,'trade_monitor_open',return_value=True):
            old,_=b.advance({},s,market(106),False,True,now=BASE,log=False)
        old['journalCheckedAt']=BASE
        conn=Mock()
        conn.execute.return_value.fetchall.return_value=[('fixture',s,old,s['trade'])]
        with patch.object(j.time,'time',return_value=(BASE+30000)/1000),patch.object(b,'trade_monitor_open',return_value=True),patch.object(b,'analyze',return_value=market(106,BASE+30000)),patch.object(j.product_trade_history,'append'),patch.object(j.product_trade_history,'calculate',return_value=None),patch.object(j,'event') as event:
            j.observe(conn,{})
        state=json.loads(conn.execute.call_args.args[1][0])
        self.assertEqual(state['exitProtectionEvidence']['status'],'observed-model-only')
        self.assertNotIn('exitProtectionEvidence',event.call_args.args[3])
    def test_foreign_fake_or_late_advisory_not_inferred(self):
        for change in ({'tradeId':'foreign'},{'test':True},{'generatedAt':NOW+999999},{'kind':'general'}):
            s,rows=self.fixture()
            self.event(s,rows,0,change=change)
            self.assertIsNone(h.replay(rows,s)['recommendationTiming'])
        s,rows=self.fixture();self.event(s,rows,3)
        timing=h.replay(rows,s)['recommendationTiming']
        self.assertEqual(timing['laterObservations'],0)
        self.assertIsNone(timing['possibleEarlierExitCostCHF'])
if __name__=='__main__':unittest.main()
