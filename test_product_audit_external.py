import unittest
from datetime import datetime, timezone
from unittest.mock import patch
import product_audit_external as ext


class ExternalProductAuditTests(unittest.TestCase):
    def test_exact_restore_through_distinct_private_key(self):
        sample = {'lastCheckedAt':datetime.now(timezone.utc).isoformat(), 'items':[{'n':2**56+1}]}
        packets = {}
        def rpc(request):
            if request['op'] == 'save':
                self.assertNotEqual(request['key'], 'default')
                packets['product-audit'] = {'report':request['report'],'at':request['at']}
                return True
            self.assertEqual(request['views'][0]['key'],ext.KEY)
            return packets
        with patch.object(ext,'rpc',rpc):
            ext.transfer(sample)

    def test_conflicting_readback_is_unverified(self):
        sample = {'lastCheckedAt':datetime.now(timezone.utc).isoformat()}
        with patch.object(ext,'rpc',side_effect=[True,{}]), self.assertRaises(ValueError):
            ext.transfer(sample)

    def test_old_source_is_never_redated(self):
        with patch.object(ext,'rpc') as rpc:
            ext.transfer({'lastCheckedAt':'2020-01-01T00:00:00Z'})
            rpc.assert_not_called()
