import unittest
from unittest.mock import patch
from cryptography.hazmat.primitives.asymmetric import ec
from bob_consumer import BobPolicyConsumer
class ConsumerTests(unittest.TestCase):
 def setUp(self): self.c=BobPolicyConsumer(ec.generate_private_key(ec.SECP256R1()))
 def test_virtual_scope(self):
  with patch.object(self.c,'_request',return_value={'revision':2,'allowed':True,'scope':'virtual-only'}) as call:
   self.assertTrue(self.c.virtual_test_permitted(25));call.assert_called_once_with('evaluate-simulation',{'amount':25,'mode':'simulation'})
   self.assertFalse(self.c.virtual_test_permitted(True));self.assertFalse(self.c.virtual_test_permitted(1001))
 def test_denial_unavailable_and_no_other_scope(self):
  with patch.object(self.c,'_request',side_effect=OSError()): self.assertFalse(self.c.virtual_test_permitted(5));self.assertIsNone(self.c.metadata_policy())
  with patch.object(self.c,'_request',return_value={'revision':2,'allowed':True,'scope':'other'}): self.assertFalse(self.c.virtual_test_permitted(5))
 def test_metadata_scoped_and_bounded(self):
  with patch.object(self.c,'_request',return_value={'revision':4,'allowed':True,'scope':'metadata-only','retention':10}): self.assertEqual(self.c.metadata_policy(),{'revision':4,'retention':10})
  with patch.object(self.c,'_request',return_value={'revision':4,'allowed':True,'scope':'metadata-only','retention':100}): self.assertIsNone(self.c.metadata_policy())
if __name__=='__main__': unittest.main()
