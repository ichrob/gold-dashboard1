import copy
import json
import unittest
from unittest.mock import Mock,patch
from datetime import datetime,timezone
import trade_portfolio_alerts as p
import trade_auto_monitor as a
import quote_runtime as q
import trade_holiday_review as h
import test_trade_holiday_review as review_tests
import test_trade_auto_monitor as auto_tests
from test_trade_protection_observation import NOW, product, raw, iso

def event(tid, now=NOW, kind='stop-near'):
    return {'title':'fixture','body':'model-only fixture','tag':'normal',
        'data':{'kind':'trade','tradeId':tid,'eventKind':kind,'generatedAt':now,
                'dataAt':now-5000,'expiresAt':now+180000}}

class PortfolioTests(unittest.TestCase):
    def test_separate_identity_and_expiry(self):
        one=p.remember({},'one',[event('one'),event('two')],NOW)
        two=p.remember({},'two',[event('two')],NOW)
        self.assertEqual(len(one),1)
        self.assertNotEqual(one[0]['key'],two[0]['key'])
        self.assertNotEqual(one[0]['message']['tag'],two[0]['message']['tag'])
        self.assertEqual(one[0]['message']['data']['dataAt'],NOW-5000)
        self.assertEqual(p.live_alerts(one,'one',NOW+180000),[])
        self.assertEqual(p.live_alerts(one,'two',NOW),[])
        self.assertEqual(p.remember({'portfolioOutbox':one},'one',[event('one')],NOW),one)
    def test_anchored_idle_and_manual_selection(self):
        ids={'one','two'}
        self.assertEqual(p.recipient_anchor(True,{'journalTradeId':'one','trade':{'tradeId':'one'}},ids,'two'),(True,'one'))
        self.assertEqual(p.recipient_anchor(True,{'journalTradeId':'one','trade':{'tradeId':'one'}},ids,'one'),(False,None))
        self.assertEqual(p.recipient_anchor(False,{},ids,'two'),(True,None))
        self.assertEqual(p.recipient_anchor(True,{'trade':{'tradeId':'manual'}},ids,'two'),(False,None))
        self.assertEqual(p.recipient_anchor(True,{'trade':{'tradeId':'manual'},'journalTradeId':'one'},ids,'two'),(False,None))
        self.assertEqual(p.recipient_anchor(False,{'trade':{'tradeId':'manual'}},ids,'two'),(False,None))
    def test_retry_only_failed_secondary_preserves_primary_and_other_trade(self):
        c=Mock()
        cfg={'journalTradeId':'one','trade':{'tradeId':'one'}}
        prev={'trade':{'tradeId':'one','stop':123},'risk':{'checkedAt':4}}
        c.execute.return_value.fetchall.return_value=[(3,{'endpoint':'fixture'},True,cfg,prev)]
        pending=[('one',p.remember({},'one',[event('one')],NOW)),
                 ('two',p.remember({},'two',[event('two')],NOW))]
        send=Mock(return_value=False);log=Mock()
        self.assertEqual(p.deliver(c,{'one','two'},pending,send,log,NOW),0)
        self.assertEqual(send.call_count,1)
        msg=send.call_args.args[1]
        self.assertEqual(msg['data']['tradeId'],'two')
        self.assertEqual(msg['data']['portfolioAnchor'],'one')
        self.assertEqual(log.call_args.args[3],'delivery-failed')
        self.assertFalse(any(x.args[0].startswith('UPDATE subscriptions') for x in c.execute.call_args_list))
        c.reset_mock();send.reset_mock();send.return_value=True
        self.assertEqual(p.deliver(c,{'one','two'},pending,send,log,NOW+30000),1)
        saved=json.loads(c.execute.call_args.args[1][0])
        self.assertEqual(saved['trade'],prev['trade']);self.assertEqual(saved['risk'],prev['risk'])
        self.assertEqual(saved['portfolioSeen'],['two'])
        self.assertEqual(log.call_args.args[3],'provider-accepted')
        c.execute.return_value.fetchall.return_value=[(3,{'endpoint':'fixture'},True,cfg,saved)]
        send.reset_mock()
        self.assertEqual(p.deliver(c,{'one','two'},pending,send,log,NOW+60000),0)
        send.assert_not_called()
    def test_zero_work_without_multiple_or_pending(self):
        c=Mock();send=Mock()
        for active,pending in [({'one'},[('one',[])]),({'one','two'},[])]:
            self.assertEqual(p.deliver(c,active,pending,send,Mock(),NOW),0)
        c.execute.assert_not_called();send.assert_not_called()
    def test_risk_test_and_expired_are_not_routed(self):
        for patch_ in ({'riskOnly':True},{'test':True},{'expiresAt':NOW},{'tradeId':'foreign'}):
            e=event('one');e['data'].update(patch_)
            self.assertEqual(p.remember({},'one',[e],NOW),[])
    def test_two_idle_positions_distinct_alerts(self):
        c=Mock();c.execute.return_value.fetchall.return_value=[(1,{},False,{}, {})]
        send=Mock(return_value=True)
        pending=[(t,p.remember({},t,[event(t)],NOW)) for t in ('one','two')]
        self.assertEqual(p.deliver(c,{'one','two'},pending,send,Mock(),NOW),2)
        self.assertEqual({m.args[1]['data']['tradeId'] for m in send.call_args_list},{'one','two'})
        self.assertTrue(all(m.args[1]['data']['portfolioAnchor'] is None for m in send.call_args_list))

class CachedActivationTests(unittest.TestCase):
    def test_distinct_identity_and_cap(self):
        rows=[('one',{'product':{'isin':'A'}})]
        self.assertTrue(a.distinct_slot(rows,'B'));self.assertFalse(a.distinct_slot(rows,'A'))
        self.assertFalse(a.distinct_slot(rows+[('x',{})],'B'))
        self.assertFalse(a.distinct_slot(rows*4,'B'))
    def test_bundle_reference_original_clocks(self):
        bundle={'spots':{'spot_price_as_of':iso(NOW-1000),'is_genuine_xauusd_spot':True,'xaus':4000,
                         'usd_eur_meta':{'rate':.9,'fetchedAt':iso(NOW-2000),'sourceAt':iso(NOW-2000)}}}
        self.assertTrue(a.bundle_reference(iso(NOW-3000),'EUR',bundle,NOW)['available'])
        self.assertFalse(a.bundle_reference(iso(NOW-91000),'EUR',bundle,NOW)['available'])
        missing=copy.deepcopy(bundle);missing['spots']['usd_eur_meta'].pop('sourceAt')
        self.assertFalse(a.bundle_reference(iso(NOW-3000),'EUR',missing,NOW)['available'])
    def test_quote_cache_nonblocking_no_fetch(self):
        quote={'isin':'fixture','metadata':{'status':1},'sourceFailure':False}
        with patch.object(q,'_RETAINED',{'fixture':(100.,quote)}),patch.object(q,'_READY',{}),patch.object(q,'_PENDING',{}),patch.object(q,'_FAILURES',{}),patch.object(q.time,'monotonic',return_value=105.),patch.object(q._POOL,'submit') as fetch:
            result=q.peek_recent('fixture')
            self.assertEqual(result,quote);result['isin']='changed'
            self.assertEqual(q.peek_recent('fixture')['isin'],'fixture')
            with q._LOCK:self.assertIsNone(q.peek_recent('fixture'))
            fetch.assert_not_called()
            with patch.object(q.time,'monotonic',return_value=200.):self.assertIsNone(q.peek_recent('fixture'))
    def test_cached_activation_requires_native_original_quote(self):
        prod=product();r={'isin':prod['isin'],'priceEur':prod['entry'],'quantity':prod['quantity']}
        item=raw(prod,6,NOW)
        self.assertIsNotNone(a.cached_activation_quote(r,item,NOW))
        self.assertIsNone(a.cached_activation_quote(r,{**item,'priceKind':'issuer-chart'},NOW))
        self.assertIsNone(a.cached_activation_quote(r,item,NOW+91000))
    def test_second_candidate_attempt_uses_only_cached_quote(self):
        from contextlib import contextmanager
        prod=product();r={'isin':prod['isin'],'priceEur':prod['entry'],'quantity':prod['quantity'],
            'orderIdDigest':'a'*64}
        c=Mock();c.execute.return_value.fetchall.side_effect=[[('one',{'product':{'isin':'different'}})],[('mail',{'result':r})],[]]
        c.execute.return_value.fetchone.return_value=None
        @contextmanager
        def db():yield c
        with patch.object(a.workflow,'eligible_purchase',return_value=True),patch.object(a,'activate',return_value=True) as activate,patch.object(a.time,'time',return_value=NOW/1000):
            peek=Mock(return_value=raw(prod,6,NOW))
            self.assertTrue(a.try_cached_additional(db,{},peek))
            peek.assert_called_once_with(r['isin'])
            self.assertTrue(activate.call_args.kwargs['additional'])
    def test_actual_additional_activation_checks_guard_before_import(self):
        from contextlib import contextmanager
        fixture=auto_tests.AutoMonitorTests()
        r=fixture.receipt()
        pending={'tradeId':'degiro-email-'+'a'*64,'recordOnly':True,'active':False,
                 'purchase':{'executedLocal':r['executedLocal']}}
        market=dict(ready=True,priceFresh=True,monitorPlan=dict(direction='LONG',entry=4000,stop=3980,target=4040))
        for other,expected in [('different',True),(r['isin'],False)]:
            with self.subTest(other=other):
                c=Mock()
                c.execute.return_value.fetchall.return_value=[('first',{'product':{'isin':other}})]
                c.execute.return_value.fetchone.return_value=(False,pending)
                @contextmanager
                def db():yield c
                with patch.object(a.workflow,'import_purchase',return_value={'tradeId':pending['tradeId']}) as imp,patch.object(a.curve,'calculate',return_value={'fxRate':.9}),patch.object(a.bp,'analyze',return_value=market),patch('real_trade_journal.handle') as save,patch('real_trade_journal.event') as journal_event,patch('real_trade_journal.sync_devices'):
                    self.assertEqual(a.activate(db,{},'mail',r,fixture.quote(),fixture.lookup,additional=True),expected)
                    if expected:
                        self.assertTrue(imp.call_args.kwargs['allow_distinct_active'])
                        self.assertTrue(save.call_args.args[2]['trade']['active'])
                        self.assertFalse(journal_event.call_args.args[3]['brokerOrder'])
                        c.commit.assert_called_once()
                    else:
                        imp.assert_not_called();save.assert_not_called()
    def test_replay_strategies_are_observed_marks_only(self):
        snapshot,rows=review_tests.ReviewTests().fixture()
        v=h.replay(rows,snapshot)
        comparisons={x['rule']:x for x in v['strategyComparisons']}
        self.assertEqual(len(comparisons),4)
        self.assertEqual(comparisons['giveback-25pct-of-observed-positive-peak']['triggerMarkBeforeSaleCostsCHF'],2)
        self.assertEqual(comparisons['giveback-50pct-of-observed-positive-peak']['triggerMarkBeforeSaleCostsCHF'],1)
        self.assertIsNone(comparisons['positive-peak-break-even']['triggerAt'])
        self.assertTrue(all(x['hypotheticalFill'] is None and x['netProfitCHF'] is None for x in comparisons.values()))
        self.assertFalse(v['winnerConfirmed'])
        self.assertEqual(h.replay([],snapshot)['strategyComparisons'],[])

if __name__=='__main__':unittest.main()
