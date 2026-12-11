import threading
import unittest
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from unittest.mock import Mock, patch
import auto_collection
import investing_card as c


class CfdBackgroundTests(unittest.TestCase):
    def setUp(self):
        # Open-market fixtures must not inherit the real CI runner's weekend clock.
        now = datetime(2026, 12, 10, 10, 0, tzinfo=timezone.utc)
        clock = patch.object(c.time, 'time', return_value=now.timestamp())
        clock.start(); self.addCleanup(clock.stop)
        self.quote = dict(price=4171.75, at=now.isoformat(),
                          realtimeCfd=True, isExchangeRealtime=False, kind='cfd')
        for name, value in (('_cached', None), ('_last_observed', None), ('_next_fetch', 0), ('_health', {'state':'starting','lastCheckedAt':None,'sourceAt':None,'providerMarketOpen':None})):
            p=patch.object(c,name,value);p.start();self.addCleanup(p.stop)

    def test_background_collection_without_browser_and_shared_fetch(self):
        with patch.object(c,'_fetch',return_value=self.quote) as source:
            c.collect_once()
            with ThreadPoolExecutor(max_workers=4) as pool:
                quotes=list(pool.map(lambda _:c.fetch(),range(8)))
            self.assertEqual(source.call_count,1)
            self.assertTrue(all(q['at']==self.quote['at'] for q in quotes))
            self.assertEqual(c.health()['state'],'current')
            quotes[0]['price']=9999
            self.assertEqual(c.fetch()['price'],4171.75)

    def test_failure_clears_current_data_and_recovers_next_cycle(self):
        with patch.object(c,'_fetch',return_value=self.quote):c.collect_once()
        with patch.object(c,'_next_fetch',0),patch.object(c,'_fetch',side_effect=OSError('offline')):
            c.collect_once()
            self.assertEqual(c.health()['state'],'unavailable')
            self.assertEqual(c.health()['sourceAt'],self.quote['at'])
            with self.assertRaises(OSError):c.fetch()
        with patch.object(c,'_next_fetch',0),patch.object(c,'_fetch',return_value=self.quote):
            c.collect_once();self.assertEqual(c.health()['state'],'current')


    def test_safe_provider_failure_codes_preserve_source_age_and_recover(self):
        from urllib.error import HTTPError, URLError
        provider_errors = [
            (HTTPError(c.URL,403,'ignored',{},None),'http-403'),
            (HTTPError(c.URL,429,'ignored',{},None),'http-429'),
            (HTTPError(c.URL,503,'ignored',{},None),'http-503'),
            (TimeoutError('ignored'),'provider-timeout'),
            (URLError(TimeoutError('ignored')),'provider-timeout'),
            (URLError(OSError('private detail')),'provider-network'),
            (ValueError('private body'),'provider-content-invalid'),
            (OSError('private address'),'provider-network'),
        ]
        with patch.object(c,'_fetch',return_value=self.quote):
            c.collect_once()
        original = c.health()['sourceAt']
        for err, expected in provider_errors:
            with self.subTest(expected=expected):
                with patch.object(c,'_next_fetch',0):
                    with patch.object(c,'_fetch',side_effect=err):
                        c.collect_once()
                state = c.health()
                self.assertEqual(state['state'],'unavailable')
                self.assertEqual(state['sourceAt'],original)
                self.assertEqual(state['failureCode'],expected)
                self.assertGreater(state['failureAt'],0)
                self.assertNotIn('private',str(state))
        with patch.object(c,'_next_fetch',0):
            with patch.object(c,'_fetch',return_value=self.quote):
                c.collect_once()
        self.assertEqual(c.health()['state'],'current')
        self.assertIsNone(c.health()['failureCode'])
        self.assertIsNone(c.health()['failureAt'])

    def test_cooldown_does_not_replace_original_http_block_reason(self):
        from urllib.error import HTTPError
        with patch.object(c,'_fetch',side_effect=HTTPError(c.URL,403,'blocked',{},None)):
            c.collect_once()
        stamp = c.health()['failureAt']
        self.assertEqual(c.health()['failureCode'],'http-403')
        with patch.object(c,'_next_fetch',float('inf')):
            c.collect_once()
        self.assertEqual(c.health()['state'],'unavailable')
        self.assertEqual(c.health()['failureCode'],'http-403')
        self.assertEqual(c.health()['failureAt'],stamp)
        self.assertIsNone(c.health()['sourceAt'])

    def test_cached_source_never_gets_a_new_time_or_realtime_label(self):
        epoch=datetime.fromisoformat(self.quote['at']).timestamp()
        with patch.object(c,'_fetch',return_value=self.quote):c.collect_once()
        with patch.object(c.time,'time',return_value=epoch+121):
            q=c.fetch()
            self.assertFalse(q['realtimeCfd'])
            self.assertEqual(q['at'],self.quote['at'])
            self.assertEqual(c.health()['state'],'stale')

    def test_actual_weekend_close_keeps_near_close_original(self):
        now = datetime(2026, 12, 11, 22, 1, tzinfo=timezone.utc).timestamp()
        quote = {**self.quote, 'at': datetime.fromtimestamp(now-60, timezone.utc).isoformat()}
        with patch.object(c.time, 'time', return_value=now), \
             patch.object(c, '_fetch', return_value=quote):
            c.collect_once()
            self.assertEqual(c.health()['state'], 'closed')
            self.assertEqual(c.health()['sourceAt'], quote['at'])
            self.assertFalse(c.fetch()['realtimeCfd'])

    def test_provider_close_is_healthy_only_while_source_checks_continue(self):
        now=datetime(2026,10,15,21,30,tzinfo=timezone.utc).timestamp()
        closed={**self.quote,'at':datetime.fromtimestamp(now-1800,timezone.utc).isoformat(),
                'realtimeCfd':False,'providerMarketOpen':False}
        with patch.object(c.time,'time',return_value=now), \
             patch.object(c.background_push,'degiro_session',return_value='night'), \
             patch.object(c,'_fetch',return_value=closed):
            c.collect_once()
            self.assertEqual(c.health()['state'],'closed')
        with patch.object(c.time,'time',return_value=now+651), \
             patch.object(c.background_push,'degiro_session',return_value='night'):
            self.assertEqual(c.health()['state'],'stale')

    def test_provider_close_survives_only_bounded_night_pause_errors(self):
        now=datetime(2026,10,26,21,0,tzinfo=timezone.utc).timestamp()
        closed={**self.quote,'at':datetime.fromtimestamp(now-1,timezone.utc).isoformat(),
                'realtimeCfd':False,'providerMarketOpen':False}
        with patch.object(c.time,'time',return_value=now), \
             patch.object(c.background_push,'degiro_session',return_value='night'), \
             patch.object(c,'_fetch',return_value=closed):
            c.collect_once()
        with patch.object(c.time,'time',return_value=now+300), \
             patch.object(c.background_push,'degiro_session',return_value='night'), \
             patch.object(c,'_next_fetch',0), \
             patch.object(c,'_fetch',side_effect=OSError('provider closed')):
            c.collect_once()
            self.assertEqual(c.health()['state'],'closed')
        with patch.object(c.time,'time',return_value=now+c.PROVIDER_CLOSE_ERROR_GRACE_SECONDS+1), \
             patch.object(c.background_push,'degiro_session',return_value='night'), \
             patch.object(c,'_next_fetch',0), \
             patch.object(c,'_fetch',side_effect=OSError('still offline')):
            c.collect_once()
            self.assertEqual(c.health()['state'],'unavailable')

    def test_collector_repeats_without_any_browser_request(self):
        stop=threading.Event()
        cycles=[]
        def wait(seconds):
            cycles.append(seconds)
            if len(cycles)==2:stop.set()
        with patch.object(c.background_push,'gold_weekend_seconds_remaining',return_value=0),patch.object(c.background_push,'degiro_poll_seconds',return_value=30),patch.object(stop,'wait',side_effect=wait),patch.object(c,'collect_once') as collect:
            c._collect(stop)
            self.assertEqual(collect.call_count,2)
            self.assertTrue(all(1<=seconds<=30 for seconds in cycles))

    def test_start_is_independent_of_comparison_hours(self):
        with patch.object(auto_collection,'enabled',return_value=True),patch.object(auto_collection,'in_window',return_value=False),patch.object(auto_collection,'_thread',Mock(is_alive=lambda:True)),patch('future_comparison.start'),patch('spot_daily_change.start'),patch.object(c,'start') as start:
            auto_collection.start();start.assert_called_once()

    def test_poll_interval_counts_from_request_start(self):
        with patch.object(c.time,'monotonic',side_effect=[0,0,30,30]),patch.object(c,'_fetch',return_value=self.quote) as fetch:
            c.fetch();c.fetch()
            self.assertEqual(fetch.call_count,2)

    def test_old_or_conflicting_source_cannot_replace_new_observation(self):
        with patch.object(c,'_fetch',return_value=self.quote):c.fetch()
        for change in ({'at':'2026-01-01T00:00:00+00:00'}, {'price':4200}):
            with patch.object(c,'_next_fetch',0),patch.object(c,'_fetch',return_value={**self.quote,**change}):
                with self.assertRaises(ValueError):c.fetch()
                self.assertEqual(c._last_observed,self.quote)
                self.assertIsNone(c._cached)

    def test_source_request_has_cache_key_but_keeps_identity_check(self):
        response=Mock()
        response.url=c.URL+'?_bob_ts=123'
        response.read.return_value=b'fixture'
        response.__enter__=Mock(return_value=response)
        response.__exit__=Mock(return_value=False)
        with patch.object(c,'urlopen',return_value=response) as request,patch.object(c,'parse',return_value=self.quote):
            c._fetch()
            self.assertIn('?_bob_ts=',request.call_args.args[0].full_url)
            response.url='https://example.com/commodities/gold?_bob_ts=123'
            with self.assertRaises(ValueError):c._fetch()

    def test_start_is_singleton(self):
        with patch.object(c,'_thread',None),patch.object(c.threading,'Thread') as thread:
            thread.return_value.is_alive.return_value=True
            c.start();c.start()
            thread.assert_called_once()
            thread.return_value.start.assert_called_once()

if __name__=='__main__':unittest.main()
