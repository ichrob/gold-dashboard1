import unittest
from datetime import datetime, timezone, timedelta
from unittest.mock import Mock, patch
import fx_data as f

class FxFailoverTests(unittest.TestCase):
    def setUp(self):
        self.now=datetime(2026,10,8,16,0,tzinfo=timezone.utc)
        self.at=(self.now-timedelta(seconds=20)).isoformat()
        self.primary=dict(result='success',base='USD',rates=dict(EUR=.9,CHF=.8),
            effective_at=dict(EUR=self.at,CHF=self.at),data_updated_at=self.at,
            source='live',sources=dict(EUR='live',CHF='live'),market_session='open')
    def tick(self,symbol):
        return dict(symbol=symbol,bid=1.1 if symbol=='EURUSD' else .8,
            ask=1.1 if symbol=='EURUSD' else .8,lastQuoteAt=self.at,
            timestamp=self.now.isoformat(),stale=False,marketState='open')
    def test_fresh_primary_no_backup(self):
        fetch=Mock(return_value=self.primary)
        self.assertEqual(f.fetch_rates(fetch,now=self.now)['rates']['EUR'],.9)
        self.assertEqual(fetch.call_count,1)
    def test_stale_primary_switch_and_inversion(self):
        old=(self.now-timedelta(minutes=16)).isoformat()
        self.primary.update(data_updated_at=old,effective_at=dict(EUR=old,CHF=old))
        def fetch(url,*a,**kw):
            return self.primary if 'exchangerate' in url else self.tick(url.rsplit('/',1)[1])
        out=f.fetch_rates(fetch,now=self.now)
        self.assertTrue(out['backupActive'])
        self.assertAlmostEqual(out['rates']['EUR'],1/1.1)
        self.assertEqual(out['effective_at']['EUR'],self.at)
    def test_all_down_retain_original_clock(self):
        out=f.fetch_rates(Mock(side_effect=OSError('offline')),self.primary,self.now)
        self.assertEqual(out['data_updated_at'],self.at)
        self.assertEqual(len(out['fetchDiagnostics']),2)
    def test_reject_stale_wrong_future_closed_crossed(self):
        for change in [dict(lastQuoteAt=(self.now-timedelta(minutes=6)).isoformat()),
                       dict(lastQuoteAt=(self.now+timedelta(seconds=1)).isoformat()),
                       dict(symbol='XAUUSD'),dict(stale=True),dict(marketState='closed'),
                       dict(bid=2,ask=1),dict(bid=float('nan')),dict(lastQuoteAt='2026-10-08T16:00:00')]:
            with self.subTest(change=change),self.assertRaises(ValueError):
                f.parse_tick({**self.tick('EURUSD'),**change},'EURUSD',self.now)
    def test_old_backup_cannot_replace_newer_saved(self):
        out=f.fetch_rates(Mock(side_effect=OSError('offline')),self.primary,self.now)
        self.assertEqual(out['rates'],self.primary['rates'])

    def test_tick_updated_during_request_uses_receipt_time(self):
        receipt=self.now+timedelta(seconds=5)
        def fetch(url,*a,**kw):
            if 'exchangerate' in url: raise OSError('offline')
            tick=self.tick(url.rsplit('/',1)[1])
            tick['lastQuoteAt']=(self.now+timedelta(seconds=2)).isoformat()
            return tick
        with patch('fx_data.datetime') as clock:
            clock.now.return_value=receipt
            clock.fromisoformat.side_effect=datetime.fromisoformat
            out=f.fetch_rates(fetch)
        self.assertTrue(out['backupActive'])
        self.assertEqual(out['effective_at']['EUR'],(self.now+timedelta(seconds=2)).isoformat())
        # Explicit evaluation time still rejects truly future observations.
        with self.assertRaises(ValueError):f.fetch_rates(fetch,now=self.now)

    def test_primary_with_cached_currency_tries_backup(self):
        self.primary['sources']['CHF']='cached'
        fetch=Mock(side_effect=lambda url,*a,**kw:self.primary if 'exchangerate' in url else self.tick(url.rsplit('/',1)[1]))
        out=f.fetch_rates(fetch,now=self.now)
        self.assertTrue(out['backupActive'])
        self.assertEqual(fetch.call_count,3)

    def test_model_fresh_standby_preferred_without_extra_requests(self):
        import copy
        standby=dict(copy.deepcopy(self.primary),backupActive=True)
        old=(self.now-timedelta(seconds=75)).isoformat()
        self.primary.update(data_updated_at=old,effective_at=dict(EUR=old,CHF=old))
        for alternative, expected in ((standby,self.at),(None,old),
                                      (dict(self.primary,backupActive=True),old)):
            with self.subTest(expected=expected), patch.object(f,'peek_backup',return_value=alternative):
                fetch=Mock(return_value=self.primary)
                out=f.fetch_rates(fetch,now=self.now)
                self.assertEqual(out['data_updated_at'],expected)
                fetch.assert_called_once()

    def test_cached_fx_prefers_model_fresh_standby_without_http_or_retiming(self):
        import copy
        import time
        import sg_quotes as sg
        standby=dict(copy.deepcopy(self.primary),backupActive=True)
        old=(self.now-timedelta(seconds=75)).isoformat()
        self.primary.update(data_updated_at=old,effective_at=dict(EUR=old,CHF=old))
        saved=(time.monotonic(),copy.deepcopy(self.primary))
        with patch.dict(sg._INPUT_CACHE,{'fx':saved},clear=True), \
             patch('sg_quotes.datetime',wraps=datetime) as clock, \
             patch.object(f,'peek_backup',return_value=standby), \
             patch.object(f,'fetch_rates') as network:
            clock.now.return_value=self.now
            out=sg.market_input('fx')
            self.assertEqual(out['data_updated_at'],self.at)
            self.assertEqual(sg._INPUT_CACHE['fx'],saved)
            network.assert_not_called()
            out['rates']['EUR']=1
            self.assertEqual(standby['rates']['EUR'],.9)

    def test_research_pairs_survive_other_currency_failure_without_extra_requests(self):
        for symbol,ccy in [('EURUSD','EUR'),('USDCHF','CHF')]:
            with self.subTest(symbol=symbol),patch.dict(f._research_pairs,{},clear=True):
                def fetch(url,*a,**kw):
                    if url.endswith(symbol):
                        return self.tick(symbol)
                    raise OSError('other pair unavailable')
                req=Mock(side_effect=fetch)
                with self.assertRaises(OSError):
                    f.backup(req,self.now)
                self.assertEqual(req.call_count,2)
                out=f.research_pair_snapshot(self.now)
                self.assertEqual(set(out),{ccy})
                self.assertEqual(out[ccy]['fetchedAt'],self.at)
                self.assertTrue(out[ccy]['researchOnly'])
                self.assertFalse(out[ccy]['tradeApproved'])
                self.assertEqual(f.research_pair_snapshot(self.now+timedelta(seconds=41)),{})
                out[ccy]['rate']=99
                self.assertNotEqual(f.research_pair_snapshot(self.now)[ccy]['rate'],99)

    def test_research_primary_independent_but_all_original_clocks_required(self):
        import copy
        for bad in (None,'cached','future','stale'):
            with self.subTest(bad=bad),patch.dict(f._research_pairs,{},clear=True):
                p=copy.deepcopy(self.primary)
                if bad is None: del p['rates']['CHF']
                elif bad=='cached': p['sources']['CHF']='cached'
                elif bad=='future': p['effective_at']['CHF']=(self.now+timedelta(seconds=1)).isoformat()
                else: p['effective_at']['CHF']=(self.now-timedelta(seconds=61)).isoformat()
                f.remember_primary_pairs(p,self.now)
                self.assertEqual(set(f.research_pair_snapshot(self.now)),{'EUR'})
                self.assertEqual(f.research_pair_snapshot(self.now)['EUR']['fetchedAt'],self.at)
                p['data_updated_at']=(self.now+timedelta(seconds=1)).isoformat()
                f._research_pairs.clear()
                f.remember_primary_pairs(p,self.now)
                self.assertEqual(f.research_pair_snapshot(self.now),{})
