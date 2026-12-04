import os
import unittest
from unittest.mock import patch

import snaptrade_bridge as bridge


class RepeatSaveTests(unittest.TestCase):
    def test_key_change_plaintext_change_and_storage_failure(self):
        ledger = {'owner':'test', 'history':[], 'changes':[], 'journal':{}}
        with patch.object(bridge, '_LEDGER', ledger), patch.object(bridge, '_LAST_LEDGER_SEAL', None), \
             patch.dict(os.environ, PUSH_SERVICE_TOKEN='first'), patch.object(bridge, 'storage') as storage:
            storage.return_value = {'saved':True}
            bridge.save_ledger()
            first = storage.call_args.args[1]['sealed']
            bridge.save_ledger()
            self.assertEqual(storage.call_args.args[1]['sealed'], first)
            ledger['changes'].append('test change')
            storage.return_value = {'saved':False}
            with self.assertRaises(bridge.ReadError):
                bridge.save_ledger()
            self.assertEqual(bridge._LAST_LEDGER_SEAL[1],first)
            storage.return_value = {'saved':True}
            bridge.save_ledger()
            changed = storage.call_args.args[1]['sealed']
            self.assertNotEqual(changed, first)
            os.environ['PUSH_SERVICE_TOKEN'] = 'second'
            bridge.save_ledger()
            self.assertNotEqual(storage.call_args.args[1]['sealed'],changed)
            self.assertEqual(storage.call_count,5)
