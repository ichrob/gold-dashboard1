import copy,json,unittest
from datetime import datetime,timezone
from unittest.mock import patch
from classic_product_handoff import encode_list,model_terms
from degiro_product_audit import feed_binding
from product_audit_external import transfer
from test_hybrid_product_price import TestHybridProjection,BASE
class ClassicHandoffTests(unittest.TestCase):
    def setUp(self):
        self.q=TestHybridProjection().bnp()
        self.p=dict(isin=self.q['isin'],productDirection='LONG')
        self.t=datetime.now(timezone.utc).isoformat()
        self.feed=dict(products=[self.p],listOrigin='degiro-screenshot',listUploadedAt=self.t)
        self.a=dict(items=[{'isin':self.p['isin']}],listUploadedAt=self.t,lastCheckedAt=self.t)
    def test_exact_bytes_and_supersession(self):
        f=self.feed;a=self.a;h=feed_binding(f)
        self.assertEqual(json.loads(encode_list(f,a,h)['listJson']),f)
        for wrong in [None,dict(f,products=[self.p,self.p]),dict(f,listCorrection={'at':self.t}),dict(f,listOrigin='legacy')]:
            self.assertIsNone(encode_list(wrong,a,h))
        self.assertIsNone(encode_list(f,dict(a,items=[]),h))
        self.assertIsNone(encode_list(f,a,None))
    def test_same_existing_two_requests(self):
        save=[]
        def rpc(q):
            if q['op']=='save':save.append(q);return True
            return {'product-audit':{k:save[0][k] for k in ('at','report')}}
        with patch('product_audit_external.rpc',rpc):
            transfer(self.a,self.feed,feed_binding(self.feed),lambda rows:{})
        side=save[0]['report']['classicOriginalList']
        self.assertEqual(side['modelTerms'],{})
        self.assertEqual(json.loads(side['listJson']),self.feed)
    def test_only_original_current_terms(self):
        q=copy.deepcopy(self.q);q['checkedAt']=BASE.isoformat()
        f=dict(self.feed,products=[dict(isin=q['isin'])])
        out=model_terms(f,{q['isin']:q},BASE)
        self.assertIn(q['isin'],out)
        self.assertNotIn('ask',out[q['isin']])
        self.assertFalse(model_terms(f,{q['isin']:dict(q,checkedAt=self.t)},BASE))
        self.assertFalse(model_terms(f,{q['isin']:dict(q,productVerified=False)},BASE))
