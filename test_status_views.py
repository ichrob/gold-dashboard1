import time
import unittest
from unittest.mock import patch

import status_views as views


class StatusViewsTest(unittest.TestCase):
    def test_hit_does_not_open_origin(self):
        now = time.time()
        with patch.object(views, 'rpc', return_value={'risk-paper': {'at':now,'report':{'ok':True}}}), patch.object(views, 'load') as origin:
            result = views.single('risk-paper',None,123,'test',lambda *_:True)
            self.assertFalse(result['statusSource']['stale'])
            origin.assert_not_called()

    def test_invalidated_and_expired_snapshots_are_ignored(self):
        d = views.describe('risk-paper')
        for at in (time.time()-60,time.time()-1):
            with patch.dict(views._changed,{'risk-paper':time.time()}), patch.object(views,'rpc',return_value={'risk-paper':{'at':at,'report':{}}}):
                self.assertEqual(views.lookup([d]),{})

    def test_rejected_pairing_forces_new_read(self):
        with patch.object(views,'lookup',return_value={'android-diagnostic-status':{'old':True}}), patch.object(views,'load',return_value={'devices':[]}), patch.object(views,'rpc'):
            self.assertEqual(views.single('android-diagnostic-status',None,123,'test',lambda *_:False),{'devices':[]})
