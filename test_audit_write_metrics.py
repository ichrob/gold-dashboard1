import unittest
from unittest.mock import patch
import audit_write_metrics as m

class WriteMetricsTests(unittest.TestCase):
    def test_private_values_and_unknown_field_names_never_escape(self):
        old = {'items':[{'isin':'private-id','sourceObservations':[], 'private-name':'private'}]}
        new = {'items':[{'isin':'private-id','sourceObservations':['secret'], 'private-name':None}]}
        self.assertEqual(m.categories(old,new), ('other','quotes'))
        self.assertEqual(m.categories(None,new), ('initial',))
        self.assertEqual(m.categories(old,{'items':[]}), ('membership',))

    def test_report_only_once_per_window_with_one_sample_then_reset(self):
        before, after = {'items':[]}, {'items':[], 'total':1}
        with patch.object(m,'_start',None), patch.object(m,'_counts',[0,0]), patch.object(m,'_sample',None), \
             patch.object(m.time,'monotonic',side_effect=[0,1,2,900,1800]), \
             patch.object(m,'categories',wraps=m.categories) as cat, patch('builtins.print') as log:
            for flag in (False,False,True,True): m.observe(flag,before,after)
            self.assertEqual(cat.call_count,1)
            log.assert_called_once_with('BOB_AUDIT_WRITE window_s=900 clock_sql=2 payload_sql=2 first_payload_groups=report',flush=True)
            m.observe(True,before,after)
            self.assertIn('clock_sql=1 payload_sql=0 first_payload_groups=none',log.call_args.args[0])

    def test_binding_change_keeps_original_source_binding_on_full_write(self):
        import json
        import degiro_product_audit as audit
        from test_degiro_product_audit import feed, provider, ISIN, NOW
        from unittest.mock import MagicMock
        original = feed()
        previous = audit.build(original, {ISIN:provider()}, NOW)
        changed = dict(original, testSourceBinding='changed')
        conn = MagicMock()
        with patch('broker_venue_evidence.attach',return_value=original), patch('product_repair_learning.install'), \
             patch.object(m,'observe') as observed:
            audit.store(conn,changed,{ISIN:provider()},NOW+1000,previous=previous,
                        previous_source_context={'auditFeedBinding':audit.feed_binding(original)})
            self.assertIn('INSERT INTO bob_degiro_product_audit',conn.execute.call_args.args[0])
            self.assertEqual(json.loads(conn.execute.call_args.args[1][0])[audit._FEED_BINDING_KEY],
                             audit.feed_binding(changed))
            observed.assert_called_once_with(False,None,None,binding_changed=True)
