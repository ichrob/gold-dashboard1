import unittest
from datetime import datetime,timezone
from unittest.mock import Mock,patch
import trade_auto_monitor as a
import trade_workflow as w

class AutoMonitorTests(unittest.TestCase):
 def receipt(self):
  return dict(isin='DE000FG309G0',side='BUY',quantity=2,priceEur=10,status='pending-review',orderIdDigest='a'*64,executedLocal='14.10.2026 13:00:00')
 def quote(self):
  return dict(isin='DE000FG309G0',productVerified=True,currency='EUR',bid=10,bidAt='2026-10-14T11:00:00Z',
   metadata=dict(currency='EUR',direction='LONG',underlyingType='SPOT',ratio=.1,strike=3900,ko=3900),
   productModel=dict(isin='DE000FG309G0',verifiedSimpleTurbo=True))
 def lookup(self,when,currency):
  return dict(available=True,originalTime=when,maxSkewSeconds=30,goldReference=4000,fxReference=.9)
 def test_product_identity_currency_and_reference_required(self):
  p=a.product_reference(self.quote(),self.receipt(),self.lookup)
  self.assertTrue(p['referenceConfirmed']);self.assertEqual(p['entry'],10)
  for mutate in ({'productVerified':False},{'productModel':{}},{'isin':'OTHER'}):
   with self.assertRaises(ValueError):a.product_reference({**self.quote(),**mutate},self.receipt(),self.lookup)
  q=self.quote();q['metadata']['currency']='CHF'
  with self.assertRaises(ValueError):a.product_reference(q,self.receipt(),self.lookup)
  with self.assertRaises(ValueError):a.product_reference(self.quote(),self.receipt(),lambda *_:dict(available=False))
 def test_original_and_forwarded_copy_do_not_block_but_other_fill_does(self):
  r=self.receipt();copy={**r,'totalChf':20}
  now=datetime(2026,10,14,14,tzinfo=timezone.utc)
  self.assertTrue(w.eligible_purchase(r,[r,copy],now))
  self.assertFalse(w.eligible_purchase(r,[r,{**copy,'orderIdDigest':'b'*64}],now))
  self.assertFalse(w.eligible_purchase(r,[r,{**copy,'side':'SELL'}],now))
 def test_model_cannot_override_conflicting_product_evidence(self):
  for metadata, model in (
    ({'underlyingType':'FUTURE'}, {'underlying':'XAU/USD'}),
    ({'underlyingType':'SPOT'}, {'underlying':'XAG/USD'}),
    ({'direction':'LONG'}, {'direction':'SHORT'})):
   with self.subTest(metadata=metadata,model=model):
    q=self.quote();q['metadata'].update(metadata);q['productModel'].update(model)
    with self.assertRaises(ValueError):a.product_reference(q,self.receipt(),self.lookup)
 def test_active_trade_checks_terminal_without_starting_new_trade(self):
  c=Mock();snapshot={'product':{'isin':'DE000FG309G0','currency':'EUR'}}
  c.execute.return_value.fetchone.return_value=('test-trade',snapshot)
  db=Mock();db.return_value.__enter__=Mock(return_value=c);db.return_value.__exit__=Mock(return_value=False)
  fetch=Mock()
  with patch.object(a,'check_active_terminal') as check:
   a.tick(db,{},quote_fetch=fetch)
  check.assert_called_once_with(db,'test-trade',snapshot,fetch)
  fetch.assert_not_called()
 def test_delay_is_not_backdated(self):
  out=a.timing(dict(purchase=dict(executedLocal='14.10.2026 13:00:00'),monitorStartedAt='2026-10-14T11:00:30Z'))
  self.assertEqual(out['delaySeconds'],30);self.assertTrue(out['timezoneAssumed'])
 def test_closed_trade_never_reopens(self):
  r=self.receipt();c=Mock();c.execute.return_value.fetchone.side_effect=[None,(False,{'active':False})]
  c.execute.return_value.fetchall.return_value=[('mail',{'result':r})]
  db=Mock();db.return_value.__enter__=Mock(return_value=c);db.return_value.__exit__=Mock(return_value=False)
  fetch=Mock()
  with patch.object(w,'eligible_purchase',return_value=True):a.tick(db,{},quote_fetch=fetch)
  fetch.assert_not_called()

class ServerActivationTests(AutoMonitorTests):
 def test_server_start_uses_checked_model_and_real_purchase(self):
  from contextlib import contextmanager
  c=Mock();r=self.receipt()
  c.execute.return_value.fetchall.return_value=[('mail',{'result':r})]
  pending={'tradeId':'degiro-email-'+'a'*64,'recordOnly':True,'active':False,'purchase':{'executedLocal':r['executedLocal']}}
  c.execute.return_value.fetchone.side_effect=[None,None,None,(False,pending)]
  @contextmanager
  def db():yield c
  market=dict(ready=True,priceFresh=True,monitorPlan=dict(direction='LONG',entry=4000,stop=3980,target=4040))
  with patch.object(w,'eligible_purchase',return_value=True),patch.object(w,'import_purchase',return_value={'tradeId':pending['tradeId']}),patch.object(a.curve,'calculate',return_value={'fxRate':.9}),patch.object(a.bp,'analyze',return_value=market),patch('real_trade_journal.handle') as save,patch('real_trade_journal.event'),patch('real_trade_journal.sync_devices'),patch('trade_reference.bundle_lookup',side_effect=lambda when,currency,spots:self.lookup(when,currency)) as reference,patch('trade_reference.historical_lookup',side_effect=AssertionError('must use the live-aware reference route')):
   a.tick(db,{},quote_fetch=lambda _:self.quote())
  reference.assert_called_once_with(self.quote()['bidAt'],'EUR',None)
  trade=save.call_args.args[2]['trade']
  self.assertTrue(trade['active']);self.assertEqual(trade['product']['entry'],10)
  self.assertEqual(trade['stop'],3980);self.assertEqual(trade['purchase'],pending['purchase'])
 def test_sale_during_lookup_aborts_activation(self):
  from contextlib import contextmanager
  c=Mock();r=self.receipt();c.execute.return_value.fetchall.return_value=[('mail',{'result':r})]
  c.execute.return_value.fetchone.side_effect=[None,None,None]
  @contextmanager
  def db():yield c
  market=dict(ready=True,priceFresh=True,monitorPlan=dict(direction='LONG',entry=4000,stop=3980,target=4040))
  with patch.object(w,'eligible_purchase',return_value=True),patch.object(w,'import_purchase',side_effect=ValueError('Verkauf vorhanden')),patch.object(a.curve,'calculate',return_value={'fxRate':.9}),patch.object(a.bp,'analyze',return_value=market),patch('real_trade_journal.handle') as save:
   with self.assertRaises(ValueError):a.tick(db,{},quote_fetch=lambda _:self.quote(),lookup=self.lookup)
   save.assert_not_called()

class TerminalTradeTests(unittest.TestCase):
 def setUp(self):
  a._terminal_checks.clear()
  self.now=datetime(2026,12,2,9,tzinfo=timezone.utc)
  self.product={'isin':'DE000FG309G0','currency':'EUR'}
  self.quote={'isin':self.product['isin'],'productVerified':True,
    'source':'Société Générale · Direktimport','termsCheckedAt':self.now.isoformat(),
    'metadata':{'currency':'EUR','status':2,'sgStatus':8}}
 def test_exact_original_terminal_evidence_only(self):
  proof=a.terminal_evidence(self.product,self.quote,self.now)
  self.assertEqual(proof['kind'],'issuer-terminal')
  self.assertFalse(proof['settlementConfirmed'])
  for change in ({'isin':'OTHER'},{'productVerified':False},{'sourceFailure':True},
    {'source':'Model'},{'termsCheckedAt':'2026-12-01T09:00:00+00:00'},
    {'termsCheckedAt':'2026-12-02T09:01:00+00:00'},
    {'metadata':{'currency':'EUR','status':2,'sgStatus':0}},
    {'metadata':{'currency':'EUR','status':1,'sgStatus':8}},
    {'metadata':{'currency':'CHF','status':2,'sgStatus':8}},
    {'quoteFailureCode':'SG_SOURCE_UNAVAILABLE'}):
   with self.subTest(change=change):
    self.assertIsNone(a.terminal_evidence(self.product,{**self.quote,**change},self.now))
 def test_close_only_matching_active_trade_and_never_infer_settlement(self):
  import real_trade_journal as j
  import json
  snap={'active':True,'product':self.product,'monitorStartedAt':'2026-12-02T08:00:00+00:00'}
  proof=a.terminal_evidence(self.product,self.quote,self.now)
  c=Mock();c.execute.return_value.fetchone.return_value=(True,snap,self.now)
  with patch.object(j,'sync_devices') as sync,patch.object(j,'event') as event:
   self.assertTrue(j.close_issuer_terminal(c,'test-trade',snap,proof))
   sync.assert_called_once_with(c)
   event.assert_called_once()
  saved=json.loads(c.execute.call_args_list[1].args[1][0])
  self.assertFalse(saved['active']);self.assertEqual(saved['closureSource'],'issuer-terminal')
  self.assertNotIn('actualExecution',saved);self.assertNotIn('settlement',saved)
  for row in ((False,snap,self.now),(True,{**snap,'product':{**self.product,'isin':'OTHER'}},self.now),
    (True,{**snap,'monitorStartedAt':'2026-12-02T10:00:00+00:00'},self.now)):
   c=Mock();c.execute.return_value.fetchone.return_value=row
   with patch.object(j,'sync_devices') as sync:
    self.assertFalse(j.close_issuer_terminal(c,'test-trade',snap,proof))
    sync.assert_not_called()
   self.assertEqual(c.execute.call_count,1)
 def test_terminal_throttle_is_independent_per_trade_identity(self):
  fetch=Mock(return_value={})
  with patch.object(a.time,'monotonic',side_effect=[100,101,102]):
   self.assertFalse(a.check_active_terminal(Mock(),'trade-1',
    {'product':self.product},fetch))
   self.assertFalse(a.check_active_terminal(Mock(),'trade-2',
    {'product':self.product},fetch))
   self.assertFalse(a.check_active_terminal(Mock(),'trade-1',
    {'product':self.product},fetch))
  self.assertEqual(fetch.call_count,2)

class BundleReferenceTests(unittest.TestCase):
 def setUp(self):
  from datetime import datetime,timezone,timedelta
  self.now=datetime(2026,10,14,11,0,30,tzinfo=timezone.utc)
  self.raw=(self.now-timedelta(seconds=20)).isoformat()
  self.spots=dict(xaus=4000,xaus_is_spot=True,is_genuine_xauusd_spot=True,
    spot_source_type='XAU/USD spot',primary='original spot',spot_price_as_of=self.raw,
    spot_error=None,usd_eur=.9,usd_eur_meta=dict(rate=.9,indicative=True,error=None,
      source='dated FX',sourceAt=self.raw,fetchedAt=self.raw,receivedAt=self.now.isoformat()))
 def test_reuses_bundle_without_provider_io(self):
  import trade_reference as r
  with patch('trade_reference.historical_lookup',side_effect=AssertionError('no fallback required')),patch('sg_quotes.market_input',side_effect=AssertionError('no extra provider request')):
   value=r.bundle_lookup(self.raw,'EUR',self.spots,now=self.now.timestamp())
  self.assertTrue(value['available']);self.assertEqual(value['fxReference'],.9)
  self.assertEqual(value['sourceBasis'],'shared-market-bundle')
  self.assertFalse(value['isExchangeRealtime'])
 def test_invalid_or_missing_bundle_preserves_historical_gate(self):
  import trade_reference as r
  from copy import deepcopy
  from datetime import timedelta
  cases=[None,{**self.spots,'xaus_is_spot':False},
     {**self.spots,'spot_price_as_of':(self.now-timedelta(seconds=91)).isoformat()},
     {**self.spots,'usd_eur_meta':{**self.spots['usd_eur_meta'],'sourceAt':None}},
     {**self.spots,'usd_eur_meta':{**self.spots['usd_eur_meta'],'error':'stale'}},
     {**self.spots,'usd_eur_meta':{**self.spots['usd_eur_meta'],'receivedAt':(self.now+timedelta(seconds=1)).isoformat()}}]
  for candidate in cases:
   with self.subTest(candidate=candidate),patch('trade_reference.historical_lookup',return_value={'available':False}) as historic,patch('sg_quotes.market_input',side_effect=AssertionError('no extra provider request')):
    self.assertFalse(r.bundle_lookup(self.raw,'EUR',candidate,now=self.now.timestamp())['available'])
    historic.assert_called_once_with(self.raw,'EUR')
