import unittest,json
from datetime import datetime,timezone
from unittest.mock import Mock,patch
import trade_learning_review as r
import real_trade_journal as j

class LearningReviewTests(unittest.TestCase):
 def snapshot(self):
  return dict(tradeId='test',active=False,dir='LONG',product=dict(entry=10,currency='EUR'),
   purchase=dict(executedLocal='01.10.2026 10:00:00'),
   exitReceipt=dict(executedLocal='01.10.2026 11:00:00'),
   settlement=dict(purchaseTotalCHF=20,saleTotalCHF=18))
 def test_window_and_full_extrema_with_stop_trace(self):
  s=self.snapshot();c=Mock();start,end,assumed=r.window(s)
  c.execute.return_value.fetchone.return_value=(900,8,12,start,end)
  c.execute.return_value.fetchall.return_value=[(start,dict(ready=True,priceFresh=True,direction='SHORT',planAfter=dict(stop=9),recommendations=[{}])),(end,dict(planAfter=dict(stop=8)))]
  out=r.review(c,s)
  self.assertEqual(out['realizedNetCHF'],-2)
  self.assertEqual(out['modelObservations'],900)
  self.assertEqual((out['modelMaePct'],out['modelMfePct']),(-20,20))
  self.assertEqual(out['trace']['stopLoosenings'],1)
  self.assertEqual(out['trace']['adverseObservations'],1)
  self.assertTrue(assumed);self.assertFalse(out['learning']['automaticRuleChange'])
  for call in c.execute.call_args_list:
   self.assertIn('<=%s',call.args[0]);self.assertEqual(call.args[1][1:3],(start,end))
  self.assertEqual(start.astimezone(timezone.utc).hour,8)
 def test_missing_execution_window_does_not_query_post_sale_data(self):
  s=self.snapshot();s['exitReceipt']={};c=Mock()
  self.assertEqual(r.review(c,s)['modelObservations'],0);c.execute.assert_not_called()
 def test_late_settlement_preserves_closed_state(self):
  s=self.snapshot();s.pop('settlement');c=Mock()
  c.execute.return_value.fetchall.side_effect=[[('test',s)],[]]
  pair=dict(purchaseTotalCHF=20,saleTotalCHF=18,netCHF=-2)
  s['exitReceipt']['orderIdDigest']='a'*64
  with patch.object(j,'sale_matches',return_value=True),patch.object(j,'matched_email_chf_settlement',return_value=pair),patch.object(j,'event'):
   self.assertEqual(j.recover_closed_settlements(c),1)
  update=next(x for x in c.execute.call_args_list if x.args[0].startswith('UPDATE'))
  saved=json.loads(update.args[1][0])
  self.assertFalse(saved['active']);self.assertEqual(saved['evaluation']['realizedNetCHF'],-2)
  query=c.execute.call_args_list[0].args[0]
  self.assertIn("snapshot->'actualExecution' IS NULL",query)
  self.assertIn("snapshot->'settlement' IS NULL",query)
 def test_recovery_no_eligible_trades_is_noop(self):
  c=Mock();c.execute.return_value.fetchall.return_value=[]
  self.assertEqual(j.recover_closed_settlements(c),0);self.assertEqual(c.execute.call_count,1)

if __name__=='__main__':unittest.main()

class ReceiptEnrichmentTests(unittest.TestCase):
 def test_exact_receipt_only_and_conflicts_preserved(self):
  from trade_email_import import receipt_enrichment
  old=dict(status='pending-review',orderIdDigest='b'*64,isin='test',side='BUY',quantity=2,priceEur=10,executedLocal='01.10.2026 10:00:00',costsChf=.5,totalChf=None)
  new=dict(old,grossChf=18,totalChf=18.5)
  self.assertTrue(receipt_enrichment(old,new))
  for changed in (dict(new,quantity=3),dict(new,costsChf=.6),dict(new,totalChf=20),dict(new,executedLocal='02.10.2026 10:00:00')):
   self.assertFalse(receipt_enrichment(old,changed))
  self.assertFalse(receipt_enrichment(new,new))

 def test_existing_total_can_gain_consistent_fee_breakdown_without_fact_changes(self):
  from trade_email_import import receipt_enrichment
  old=dict(status='pending-review',orderIdDigest='c'*64,isin='test',side='BUY',quantity=1,priceEur=10,executedLocal='01.10.2026 11:00:00',grossChf=9,totalChf=9.5,costsChf=.5)
  fee=dict(autoFxChf=.03,transactionChf=.47,scope='single-execution',tariffConfirmed=False,sumChecked=True)
  new=dict(old,feeEvidence=fee)
  self.assertTrue(receipt_enrichment(old,new))
  self.assertTrue(receipt_enrichment(dict(old,reason='Older description'),dict(new,reason='New parser description')))
  self.assertFalse(receipt_enrichment(new,new))
  for bad in (dict(new,feeEvidence=dict(fee,transactionChf=.9)),dict(new,quantity=2),dict(new,feeEvidence=dict(fee,tariffConfirmed=True))):
   self.assertFalse(receipt_enrichment(old,bad))


class TerminalLateReceiptTests(unittest.TestCase):
 def fixture(self):
  isin='DE000FG309G0'
  buy=dict(status='pending-review',side='BUY',isin=isin,quantity=1,priceEur=10,
    orderIdDigest='a'*64,executedLocal='01.12.2026 10:00:00',costsChf=.5,totalChf=10)
  sale=dict(status='pending-review',side='SELL',isin=isin,quantity=1,priceEur=1,
    orderIdDigest='b'*64,executedLocal='01.12.2026 11:00:00',costsChf=.5,totalChf=.4)
  snap=dict(tradeId='terminal',active=False,closureSource='issuer-terminal',
    closedAt='2026-12-01T11:00:00+00:00',product=dict(isin=isin,currency='EUR',entry=10,quantity=1),
    purchase=dict(executedLocal=buy['executedLocal']),
    terminalEvidence=dict(kind='issuer-terminal',isin=isin,currency='EUR',observedAt='2026-12-01T11:00:00+00:00'))
  return snap,buy,sale
 def test_late_pair_requires_unique_complete_preterminal_sale(self):
  snap,buy,sale=self.fixture()
  matched=j.terminal_late_sale(snap,[buy,sale,dict(sale)])
  self.assertEqual(matched[1]['netCHF'],-9.6)
  for receipts in ([buy],[buy,dict(sale,quantity=.5)],
    [buy,dict(sale,priceEur=0,totalChf=0)],
    [buy,dict(sale,executedLocal='01.12.2026 13:00:00')],
    [buy,sale,dict(sale,totalChf=.6)],
    [buy,sale,dict(sale,orderIdDigest='c'*64)],
    [buy,sale,dict(buy,executedLocal='01.12.2026 10:30:00',orderIdDigest='c'*64)]):
   self.assertIsNone(j.terminal_late_sale(snap,receipts))
  self.assertIsNone(j.terminal_late_sale(dict(snap,active=True),[buy,sale]))
 def test_recovery_preserves_terminal_reason_and_does_not_write_on_conflict(self):
  snap,buy,sale=self.fixture()
  for conflict in (None,('another-trade',)):
   c=Mock()
   c.execute.return_value.fetchall.side_effect=[[('terminal',snap)],[(dict(result=buy),),(dict(result=sale),)]]
   c.execute.return_value.fetchone.return_value=conflict
   with patch.object(j,'event') as event:
    self.assertEqual(j.recover_closed_settlements(c),0 if conflict else 1)
    updates=[call for call in c.execute.call_args_list if call.args[0].startswith('UPDATE')]
    if conflict:
     self.assertEqual(updates,[]);event.assert_not_called()
    else:
     saved=json.loads(updates[0].args[1][0])
     self.assertFalse(saved['active'])
     self.assertEqual(saved['closureSource'],'issuer-terminal')
     self.assertEqual(saved['terminalEvidence'],snap['terminalEvidence'])
     self.assertEqual(saved['closedAt'],snap['closedAt'])
     self.assertEqual(saved['settlement']['netCHF'],-9.6)
     self.assertIn('keine direkte Brokerabrechnung',saved['exitReceipt']['source'])
     self.assertNotIn('actualExecution',saved)
