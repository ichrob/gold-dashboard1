"""Cached stop evidence V3 is conditional, unverified and cannot perform I/O."""
import ast
from pathlib import Path
import unittest
from types import SimpleNamespace
import trade_protection_observation as observation


class CachedStopViewTest(unittest.TestCase):
    def setUp(self):
        tree = ast.parse(Path(__file__).with_name('real_trade_journal.py').read_text())
        fn = next(x for x in tree.body if isinstance(x, ast.FunctionDef) and x.name == 'cached_stop_view')
        env = {'trade_protection_observation': observation, 'background_push': SimpleNamespace(positive=observation.positive)}
        exec(compile(ast.Module(body=[fn], type_ignores=[]), '<cached-stop-view>', 'exec'), env)
        self.view = env['cached_stop_view']
        self.now = 100000000
        self.product = {'isin':'DE0000000001','direction':'SHORT','currency':'CHF','entry':10,'quantity':4}
        self.ident = observation.identity(self.product)
        self.item = {'id':'fixture','active':True,'snapshot':{'product': self.product}}
        self.stored = {'trade':{'tradeId':'fixture','product':self.product},'cachedStopReview':{'status':'cached-unverified-stop-comparison',
            'brokerVerified':False,'activeStopVerified':False,'currency':'CHF','cachedStop':11,'modelStop':12,'retrievedAt':self.now-10000,'accountId':'never copied'}}
        self.quote = {'tradeId':'fixture','identity':self.ident,'status':'observed-gross-only','brokerVerified':False,'dataAt':self.now-1000}

    def test_exact_existing_view_only(self):
        r=self.view(self.item,self.stored,self.quote,self.now)
        self.assertEqual(r['cachedStop'],11)
        self.assertEqual(r['productQuoteAt'],self.quote['dataAt'])
        self.assertFalse(r['brokerVerified'])
        self.assertFalse(r['activeStopVerified'])
        self.assertNotIn('accountId',r)

    def test_fail_closed(self):
        import copy
        for target,key,value in [('item','active',False),('quote','identity',[]),('quote','brokerVerified',True),
                                 ('quote','tradeId','wrong'),('quote','dataAt',self.now-90001),
                                 ('cached','retrievedAt',self.now+1),('cached','retrievedAt',self.now-21600001),
                                 ('cached','currency','EUR'),('cached','activeStopVerified',True),
                                 ('cached','brokerVerified',True),('trade','tradeId','wrong')]:
            with self.subTest(target=target,key=key,value=value):
                item,stored,quote=copy.deepcopy((self.item,self.stored,self.quote))
                {'item':item,'quote':quote,'cached':stored['cachedStopReview'],'trade':stored['trade']}[target][key]=value
                self.assertIsNone(self.view(item,stored,quote,self.now))


if __name__=='__main__':
    unittest.main()
