import copy
import json
import unittest
from unittest.mock import patch
import background_push as b
from test_push_monitor import PushMonitorTests
import push_server


class BackgroundRules(unittest.TestCase):
    def setUp(self):
        self.settings=b.config({'trade':{'active':True,'tradeId':'a','instrument':'XAU/USD','dir':'LONG','entry':100,'stop':90,'initialRisk':10,'target':150}})
        self.market={'ready':True,'priceFresh':True,'price':105,'dataAt':1800000000000,'direction':'LONG','mtf':'LONG','score':80,'atr':4}
    def kinds(self,events):
        return [e['data']['eventKind'] for e in events]
    def test_analysis_failure_preserves_source_time_and_reports_computation(self):
        market=b.failed_analysis_market({'spots':{'spot_price_as_of':'2026-01-01T10:00:00Z'}})
        self.assertIsNotNone(market['dataAt'])
        self.assertFalse(market['ready'])
        state, events=b.advance({},self.settings,market,True,False,now=0)
        self.assertEqual(events,[])
        state, _=b.advance(state,self.settings,market,True,False,now=30000)
        _, events=b.advance(state,self.settings,market,True,False,now=60000)
        self.assertIn('Hintergrundanalyse ist fehlgeschlagen',events[0]['body'])
        self.assertNotIn('Berechnung mit vorhandenen Werten läuft weiter',events[0]['body'])
        self.assertIsNone(b.failed_analysis_market({'spots':{'spot_price_as_of':'2026-01-01T10:00:00'}})['dataAt'])

    def test_weekend_sleep_wakes_at_monday_midnight_in_swiss_timezone(self):
        from datetime import datetime
        from zoneinfo import ZoneInfo
        from unittest.mock import patch
        tz = ZoneInfo('Europe/Zurich')
        def stamp(month, day, hour, minute=0):
            return int(datetime(2026, month, day, hour, minute, tzinfo=tz).timestamp()*1000)
        self.assertEqual(b.gold_weekend_seconds_remaining(stamp(10, 9, 22, 59)), 0)
        self.assertEqual(b.gold_weekend_seconds_remaining(stamp(10, 9, 23, 0)), 49*3600)
        self.assertEqual(b.gold_weekend_seconds_remaining(stamp(10, 11, 23, 59)), 60)
        self.assertEqual(b.gold_weekend_seconds_remaining(stamp(10, 12, 0, 0)), 0)
        self.assertEqual(b.gold_weekend_seconds_remaining(stamp(3, 27, 23, 0)), 48*3600)
        self.assertEqual(b.gold_weekend_seconds_remaining(stamp(10, 23, 23, 0)), 50*3600)

    def test_degiro_night_hours_prepare_and_trade_window(self):
        from datetime import datetime
        from zoneinfo import ZoneInfo
        zurich=ZoneInfo('Europe/Zurich')
        def at(month,day,h,m=0):
            return int(datetime(2026,month,day,h,m,tzinfo=zurich).timestamp()*1000)
        cases=[(10,12,0,0,'night'),(10,12,7,29,'night'),
               (10,12,7,30,'preparation'),(10,12,7,59,'preparation'),
               (10,12,8,0,'trading'),(10,12,21,59,'trading'),
               (10,12,22,0,'night'),(10,9,22,59,'night'),
               (10,9,23,0,'weekend'),(10,10,12,0,'weekend'),
               (10,11,23,59,'weekend'),(10,26,7,30,'preparation'),
               (3,30,8,0,'trading')]
        for month,day,h,m,mode in cases:
            with self.subTest(date=(month,day,h,m)):
                stamp=at(month,day,h,m)
                self.assertEqual(b.degiro_session(stamp),mode)
                self.assertEqual(b.degiro_entry_allowed(stamp),mode=='trading')
        self.assertEqual(b.degiro_poll_seconds(at(10,12,7,29)),60)
        self.assertEqual(b.degiro_poll_seconds(at(10,12,7,30)),30)
        self.assertEqual(b.degiro_poll_seconds(at(10,12,22)),300)
        self.assertEqual(b.degiro_poll_seconds(at(10,12,23),True),300)
        self.assertEqual(b.degiro_poll_seconds(at(10,12,8)),30)

    def test_study_source_edge_catches_new_original_before_old_one_expires(self):
        # Regression for #1519: a scanner cycle completed at second :59
        # before the source advanced at :00. Waiting another 28 seconds left
        # stale study cycles while a newer original spot already existed.
        delay=b.study_source_edge_delay(
            30, 2, 59.0, session='trading', active_trade=False)
        self.assertEqual(delay, 6)
        next_scanner_at=59+delay
        self.assertEqual(next_scanner_at,65)
        self.assertLess(next_scanner_at-60,60)
        # Once aligned, the next ordinary 30s cycle stays on its slot.
        self.assertEqual(b.study_source_edge_delay(
            30, 2, 67.0, session='trading'), 28)
        self.assertEqual(b.study_source_edge_delay(
            30, 2, 97.0, session='trading'), 28)

    def test_study_source_edge_never_delays_live_trades_or_unrelated_cycles(self):
        for args in (
            dict(session='trading', active_trade=True),
            dict(session='night'),
            dict(session='preparation'),
            dict(session='weekend')):
            with self.subTest(args=args):
                self.assertEqual(b.study_source_edge_delay(
                    30, 2, 59.0, **args), 28)
        self.assertEqual(b.study_source_edge_delay(
            300, 2, 59.0, session='trading'), 298)
        self.assertEqual(b.study_source_edge_delay(
            30, 35, 59.0, session='trading'), 1)
        self.assertEqual(b.study_source_edge_delay(
            30, 2, float('nan'), session='trading'), 28)
        # Preserve the existing at-least-one-second protection against loops.
        self.assertGreaterEqual(b.study_source_edge_delay(
            30, 29.9, 64.9, session='trading'), 1)
        self.assertLessEqual(b.study_source_edge_delay(
            30, 2, 59.0, session='trading'), 28)

    def test_degiro_closed_window_blocks_new_entries_but_not_trade_risk(self):
        market={**self.market,'session':{'entryAllowed':False,'mode':'night'}}
        state,events=b.advance({},self.settings,market,True,False,now=0)
        self.assertEqual(events,[])
        market['dataAt']+=30000
        state,events=b.advance(state,self.settings,market,True,False,now=30000)
        self.assertNotIn('signal-change',self.kinds(events))
        risk={**market,'direction':'SHORT','baseDirection':'SHORT','price':111}
        _,events=b.advance({},self.settings,risk,True,True,now=0)
        self.assertIn('reversal',self.kinds(events))
        self.assertNotIn('signal-change',self.kinds(events))

    def test_zurich_weekend_hours_and_quote_gate(self):
        from datetime import datetime
        from zoneinfo import ZoneInfo
        tz = ZoneInfo('Europe/Zurich')
        def stamp(day, hour, minute, second=0):
            return int(datetime(2026, 10, day, hour, minute, second, tzinfo=tz).timestamp() * 1000)
        close = stamp(9, 23, 0)
        self.assertIsNone(b.gold_weekend_close(stamp(9, 22, 59)))
        self.assertEqual(b.gold_weekend_close(stamp(9, 23, 0)), close)
        self.assertEqual(b.gold_weekend_close(stamp(10, 6, 0)), close)
        self.assertEqual(b.gold_weekend_close(stamp(11, 23, 59)), close)
        self.assertIsNone(b.gold_weekend_close(stamp(12, 0, 0)))
        self.assertTrue(b.weekend_quote_at_close(stamp(10, 6, 0), stamp(9, 23, 1, 14)))
        self.assertFalse(b.weekend_quote_at_close(stamp(10, 6, 0), stamp(9, 22, 0)))
        self.assertFalse(b.weekend_quote_at_close(stamp(9, 22, 59), stamp(9, 22, 59)))
        # The local trading times must survive Switzerland's DST change.
        self.assertEqual(datetime.fromtimestamp(b.gold_weekend_close(stamp(24, 6, 0)) / 1000, tz).hour, 23)

    def test_weekend_pause_no_false_data_push_or_trade_signal(self):
        from datetime import datetime
        from zoneinfo import ZoneInfo
        tz = ZoneInfo('Europe/Zurich')
        def stamp(day, hour, minute, second=0):
            return int(datetime(2026, 10, day, hour, minute, second, tzinfo=tz).timestamp() * 1000)
        quote_at = stamp(9, 22, 59, 50)
        good = {**self.market, 'dataAt': quote_at}
        state, events = b.advance({}, self.settings, good, True, True, now=quote_at)
        self.assertEqual(events, [])
        bad = {**good, 'priceFresh': False, 'ready': False, 'price': 180}
        state, events = b.advance(state, self.settings, bad, True, True, now=stamp(9, 23, 1))
        self.assertEqual(events, [])
        self.assertEqual(state['dataStatus'], 'closed')
        self.assertTrue(state['continuedCalculation']['marketClosed'])
        state, events = b.advance(state, self.settings, bad, True, True, now=stamp(10, 6, 1))
        self.assertEqual(events, [])
        self.assertEqual(state['dataStatus'], 'closed')
        # A quote that looks fresh after close must not trigger target/stop messages.
        tempting = {**good, 'price': 180}
        state, events = b.advance(state, self.settings, tempting, True, True, now=stamp(10, 6, 2))
        self.assertNotIn('target', self.kinds(events))
        self.assertNotIn('signal-change', self.kinds(events))
        self.assertEqual(state['dataStatus'], 'closed')
        # Reopening without a fresh quote must eventually alert as a real outage.
        monday = datetime(2026, 10, 12, 0, 0, tzinfo=tz).timestamp() * 1000
        for offset, wanted in ((1, []), (31000, []), (61000, ['data-unavailable'])):
            state, events = b.advance(state, self.settings, bad, True, True, now=int(monday + offset))
            self.assertEqual(self.kinds(events), wanted)
        self.assertEqual(state['dataStatus'], 'unavailable')

    def test_weekend_pause_never_hides_old_preclose_failure(self):
        from datetime import datetime
        from zoneinfo import ZoneInfo
        tz = ZoneInfo('Europe/Zurich')
        now = int(datetime(2026, 10, 10, 6, 0, tzinfo=tz).timestamp() * 1000)
        stale = {**self.market, 'ready': False, 'priceFresh': False,
                 'dataAt': int(datetime(2026, 10, 9, 19, 0, tzinfo=tz).timestamp() * 1000)}
        state, _ = b.advance({}, self.settings, stale, True, False, now=now)
        self.assertEqual(state['dataStatus'], 'unavailable')
        self.assertFalse(state['continuedCalculation']['marketClosed'])

    def test_holiday_candle_warning_keeps_unavailable_status_and_source_time(self):
        from datetime import datetime
        from zoneinfo import ZoneInfo
        for day, expected_holiday, analysis_error, price_fresh in (
                (26, True, False, True), (27, True, False, True),
                (25, False, False, True), (26, False, True, True),
                (26, False, False, False)):
            with self.subTest(day=day, analysis_error=analysis_error, price_fresh=price_fresh):
                now = int(datetime(2026, 11, day, 20, 50,
                                   tzinfo=ZoneInfo('Europe/Zurich')).timestamp()*1000)
                market = {**self.market, 'ready': False, 'priceFresh': price_fresh,
                          'analysisError': analysis_error, 'dataAt': now,
                          'analysisBarAt': now-1800000, 'decisionReason': '5m: veraltet'}
                state = {}
                for delta in (0, 30000, 60000):
                    state, events = b.advance(state, self.settings, market,
                                              True, False, now=now+delta, log=False)
                warning = next(e for e in events if e['data']['eventKind']=='data-unavailable')
                self.assertEqual('Feiertag' in warning['title'], expected_holiday)
                if expected_holiday:
                    self.assertIn('Sonderhandelszeiten möglich', warning['body'])
                    self.assertIn('nicht bestätigt', warning['body'])
                    self.assertIn('5m: veraltet', warning['body'])
                self.assertEqual(warning['data']['dataAt'], now)
                self.assertEqual(state['dataStatus'], 'unavailable')
                self.assertFalse(state['healthy'])
                self.assertFalse(state['continuedCalculation']['marketClosed'])

    def test_personal_money_warning_requires_dated_fx_but_gold_stop_stays_active(self):
        from datetime import datetime, timezone
        now=1800000000000
        stamp=datetime.fromtimestamp(now/1000,timezone.utc).isoformat()
        product=dict(isin='DE000FG4JXV7',direction='LONG',simpleSpotTurbo=True,
                     referenceConfirmed=True,currency='EUR',bid=20,goldReference=100,
                     fxReference=.9,fxScenario=.9,ratio=.1,strike=50,ko=50,
                     entry=25,quantity=10,source='fixture',referenceAt=stamp)
        self.settings['trade'].update(product=product,personalRisk={'account':100,'percent':5})
        self.settings=b.config(self.settings)
        market={**self.market,'price':89,'dataAt':now}
        for fx in ({}, {'rate':.9,'fetchedAt':stamp,'error':'stale'},
                   {'rate':.9,'fetchedAt':'2026-01-01T00:00:00Z'},
                   {'rate':.9,'fetchedAt':stamp.split('+')[0]}):
            state,events=b.advance({},self.settings,{**market,'fx':fx},False,True,now=now,log=False)
            self.assertIn('stop-hit',self.kinds(events))
            self.assertNotIn('personal-risk',self.kinds(events))
            self.assertTrue(state['trade']['product']['fxDelayed'])
        state,events=b.advance({},self.settings,{**market,'fx':{'rate':.9,'fetchedAt':stamp}},False,True,now=now,log=False)
        self.assertIn('stop-hit',self.kinds(events))
        self.assertIn('personal-risk',self.kinds(events))
        self.assertFalse(state['trade']['product']['fxDelayed'])

    def test_stop_once_per_trade(self):
        m={**self.market,'price':89}
        s,e=b.advance({},self.settings,m,False,True);self.assertIn('stop-hit',self.kinds(e))
        self.assertEqual(b.advance(s,self.settings,m,False,True)[1],[])
        s,_=b.advance(s,self.settings,self.market,False,True)
        self.assertNotIn('stop-hit',self.kinds(b.advance(s,self.settings,m,False,True)[1]))
    def test_stop_rearms_after_two_original_clear_quotes_on_both_sides(self):
        source_start = self.market['dataAt']
        for side, sign in (('LONG', 1), ('SHORT', -1)):
            with self.subTest(side=side):
                settings = copy.deepcopy(self.settings)
                # The persisted monitor has already tightened the stop to 1R.
                settings['trade'].update(dir=side, stop=100-10*sign, target=100+50*sign)
                stop = 100+10*sign
                state = {'trade': {**settings['trade'], 'stop': stop, 'stage': 2}}

                def tick(state, seconds, distance, *, source_seconds=None, **market_changes):
                    source_seconds = seconds if source_seconds is None else source_seconds
                    market = {**self.market, 'price': stop+sign*distance, 'direction': side,
                              'mtf': side, 'dataAt': source_start+source_seconds*1000,
                              'continuedPlan': {'tradeId': 'a', 'stop': settings['trade']['stop']},
                              **market_changes}
                    next_state, events = b.advance(state, settings, market, False, True,
                                                   now=source_start+seconds*1000, log=False)
                    return next_state, [kind for kind in self.kinds(events) if kind.startswith('stop-')]

                state, events = tick(state, 0, -1)
                self.assertEqual(events, ['stop-hit'])
                self.assertEqual(state['continuedCalculation']['stopDistance'], -1)
                self.assertEqual(state['continuedCalculation']['plan']['stop'], stop)
                state, events = tick(state, 30, 1.5)
                self.assertEqual(events, [])  # Outside the near band alone is not enough.
                self.assertNotIn('stopClearPending', state['trade'])
                state, _ = tick(state, 60, 4)
                state, _ = tick(state, 90, 4, source_seconds=60)
                self.assertTrue(state['trade']['stopHitSent'])
                state, _ = tick(state, 120, 4, dataAt=None, priceFresh=False)
                self.assertNotIn('stopClearPending', state['trade'])
                state, _ = tick(state, 150, 4)
                self.assertTrue(state['trade']['stopHitSent'])
                state = json.loads(json.dumps(state))  # Existing durable state after a restart.
                state, events = tick(state, 180, 4)
                self.assertEqual(events, [])
                self.assertFalse(state['trade']['stopHitSent'])
                state, events = tick(state, 205, -1, source_seconds=180)
                self.assertEqual(events, [])
                state, events = tick(state, 210, .5)
                self.assertEqual(events, ['stop-near'])
                accepted, events = tick(state, 240, -1)
                self.assertEqual(events, ['stop-hit'])
                _, retry = tick(state, 242, -1, source_seconds=240)
                self.assertEqual(retry, ['stop-hit'])  # No persisted checkpoint on failure.
                _, repeat = tick(accepted, 270, -1)
                self.assertEqual(repeat, [])

    def test_stop_rearm_restarts_on_model_stop_change_and_does_not_survive_trade_close(self):
        now = self.market['dataAt']
        settings = copy.deepcopy(self.settings)
        state = {'trade': {**settings['trade'], 'stage': 2, 'stopHitSent': True}}
        market = {**self.market, 'price': 97}
        state, _ = b.advance(state, settings, market, False, True, now=now, log=False)
        self.assertEqual(state['trade']['stopClearPending']['stop'], 90)
        settings['trade']['stop'] = 91  # Existing journal reconciled a tighter model stop.
        market['dataAt'] = now+30000
        state, _ = b.advance(state, settings, market, False, True, now=market['dataAt'], log=False)
        self.assertTrue(state['trade']['stopHitSent'])
        self.assertEqual(state['trade']['stopClearPending']['stop'], 91)
        market['dataAt'] = now+60000
        state, events = b.advance(state, settings, market, False, False, now=market['dataAt'], log=False)
        self.assertNotIn('trade', state)
        self.assertEqual(events, [])

    def test_short_stop_and_target(self):
        self.settings['trade'].update(dir='SHORT',stop=110,target=70)
        _,e=b.advance({},self.settings,{**self.market,'price':111},False,True)
        self.assertIn('stop-hit',self.kinds(e))
        s,e=b.advance({},self.settings,{**self.market,'price':70},False,True)
        self.assertIn('target',self.kinds(e));self.assertNotIn('target',self.kinds(b.advance(s,self.settings,{**self.market,'price':69},False,True)[1]))
    def test_profit_stop_persisted_not_loosened(self):
        s,e=b.advance({},self.settings,{**self.market,'price':120},False,True)
        self.assertEqual(s['trade']['stop'],110);self.assertIn('profit-protection',self.kinds(e))
        s,e=b.advance(s,self.settings,{**self.market,'price':121},False,True)
        self.assertEqual(s['trade']['stop'],110);self.assertEqual(e,[])
    def test_finished_trailing_readback_matches_plan_and_alarm_in_both_directions(self):
        now=1800000000000
        for side,sign in (('LONG',1),('SHORT',-1)):
            with self.subTest(side=side):
                config=copy.deepcopy(self.settings)
                config['trade'].update(dir=side,stop=100-10*sign,target=100+50*sign)
                spot=100+11*sign
                market={**self.market,'direction':side,'mtf':side,'price':spot,
                        'continuedPlan':{'tradeId':'a','stop':100-10*sign,'target':100+50*sign}}
                state,events=b.advance({},config,market,False,True,now=now,log=False)
                view=state['continuedCalculation']
                self.assertEqual(state['trade']['stop'],100)
                self.assertEqual(view['plan']['stop'],state['trade']['stop'])
                self.assertEqual(view['stopDistance'],sign*(view['price']-view['plan']['stop']))
                self.assertIn('profit-protection',self.kinds(events))
                next_market={**market,'dataAt':now+30000}
                # A concurrent write can leave the stored settings on the original stop.
                # Neither distance nor alarm deduplication may regress in the next tick.
                later,events=b.advance(state,config,next_market,False,True,now=now+30000,log=False)
                view=later['continuedCalculation']
                self.assertEqual(view['plan']['stop'],later['trade']['stop'])
                self.assertEqual(view['stopDistance'],11)
                self.assertNotIn('profit-protection',self.kinds(events))

    def test_stale_early_return_keeps_original_clock_and_final_tighter_stop(self):
        now=1800000000000
        config=copy.deepcopy(self.settings)
        market={**self.market,'continuedPlan':{'tradeId':'a','stop':90,'target':150}}
        state,_=b.advance({},config,market,False,True,now=now,log=False)
        config['trade']['stop']=102
        later,_=b.advance(state,config,{'ready':False,'priceFresh':False},
                           False,True,now=now+30000,log=False)
        cal=later['continuedCalculation']
        self.assertTrue(cal['stale'])
        self.assertEqual(cal['dataAt'],now)
        self.assertEqual(cal['plan']['stop'],102)
        self.assertEqual(cal['stopDistance'],3)

    def test_reversal_and_weak_profit(self):
        s,e=b.advance({},self.settings,{**self.market,'price':111,'direction':'SHORT','mtf':'SHORT','score':20},False,True)
        self.assertIn('reversal',self.kinds(e));self.assertIn('profit-weak',self.kinds(e))
        self.assertEqual(b.advance(s,self.settings,{**self.market,'price':111,'direction':'SHORT','mtf':'SHORT','score':20},False,True)[1],[])
    def test_entry_filter_does_not_suppress_active_trade_reversal(self):
        market={**self.market,'direction':'NEUTRAL','baseDirection':'SHORT','mtf':'SHORT'}
        _,events=b.advance({},self.settings,market,True,True)
        self.assertIn('reversal',self.kinds(events))
        self.assertNotIn('signal-change',self.kinds(events))
    def test_data_outage_no_false_target_and_recovery(self):
        m={**self.market,'price':180,'priceFresh':False}
        s,e=b.advance({},self.settings,m,False,True,now=0);self.assertEqual(e,[])
        s,e=b.advance(s,self.settings,m,False,True,now=30000);self.assertEqual(e,[])
        s,e=b.advance(s,self.settings,m,False,True,now=60000);self.assertEqual(self.kinds(e),['data-unavailable'])
        s,e=b.advance(s,self.settings,self.market,False,True,now=90000);self.assertEqual(e,[])
        s,e=b.advance(s,self.settings,self.market,False,True,now=120000)
        self.assertNotIn('data-recovered',self.kinds(e))
        self.assertTrue(s['healthy'])
        self.assertTrue(s['announcedHealthy'])
    def test_genuine_early_warning_long_and_short_precede_main_signal(self):
        for side in ('LONG','SHORT'):
            now=1800000000000
            m={**self.market,'direction':'NEUTRAL','mtf':'NEUTRAL','dataAt':now,
               'session':{'entryAllowed':True}, 'earlyWarning':{
                   'version':'early-warning-v2','monitoring':True,'available':True,
                   'state':'active','direction':side,'signalBarAt':now-300000,
                   'checkedAt':now,'expiresAt':now+600000,
                   'comparisonOnly':True,'affectsApproval':False}}
            state,events=b.advance({},self.settings,m,True,False,now=now,log=False)
            alert=[e for e in events if e['data']['eventKind']=='early-warning']
            self.assertEqual(len(alert),1)
            self.assertEqual(alert[0]['data']['kind'],'general')
            self.assertEqual(alert[0]['data']['direction'],side)
            self.assertFalse(alert[0]['data']['affectsApproval'])
            self.assertNotIn('signal-change',self.kinds(events))
            _,repeat=b.advance(state,self.settings,m,True,False,now=now+30000,log=False)
            self.assertNotIn('early-warning',self.kinds(repeat))
            _,confirmed=b.advance(state,self.settings,{**m,'direction':side},True,False,now=now+30000,log=False)
            self.assertNotIn('early-warning',self.kinds(confirmed))

    def test_early_warning_requires_original_clocked_confirmations(self):
        now=1800000000000
        warning={'version':'early-warning-v2','monitoring':True,'available':True,
                 'state':'active','direction':'LONG','signalBarAt':now-300000,
                 'checkedAt':now,'expiresAt':now+600000,
                 'comparisonOnly':True,'affectsApproval':False}
        market={**self.market,'direction':'NEUTRAL','dataAt':now,
                'session':{'entryAllowed':True}, 'earlyWarning':warning}
        for change in ({'priceFresh':False},{'ready':False},
                       {'session':{'entryAllowed':False}},
                       {'direction':'LONG'},{'dataAt':now-600001},
                       {'earlyWarning':{**warning,'state':'watch'}},
                       {'earlyWarning':{**warning,'monitoring':False}},
                       {'earlyWarning':{**warning,'signalBarAt':now-600000}},
                       {'earlyWarning':{**warning,'checkedAt':now-120000}},
                       {'earlyWarning':{**warning,'expiresAt':now}},
                       {'earlyWarning':{**warning,'comparisonOnly':False}},
                       {'earlyWarning':{**warning,'affectsApproval':True}},
                       {'earlyWarning':{**warning,'direction':'NEUTRAL'}}):
            with self.subTest(change=change):
                _,events=b.advance({},self.settings,{**market,**change},True,False,now=now,log=False)
                self.assertNotIn('early-warning',self.kinds(events))
        _,events=b.advance({},self.settings,market,False,False,now=now,log=False)
        self.assertEqual(events,[])

    def test_early_warning_withdrawal_only_after_previous_sent_and_matching_bar(self):
        now=1800000000000
        active={'version':'early-warning-v2','monitoring':True,'available':True,
                'state':'active','direction':'SHORT','signalBarAt':now-300000,
                'checkedAt':now,'expiresAt':now+600000,
                'comparisonOnly':True,'affectsApproval':False}
        market={**self.market,'direction':'NEUTRAL','dataAt':now,
                'session':{'entryAllowed':True},'earlyWarning':active}
        state,events=b.advance({},self.settings,market,True,False,now=now,log=False)
        self.assertIn('early-warning',self.kinds(events))
        withdrawn={**active,'state':'withdrawn','direction':'NEUTRAL'}
        state,events=b.advance(state,self.settings,{**market,'earlyWarning':withdrawn},
                               True,False,now=now+30000,log=False)
        self.assertIn('early-warning-withdrawn',self.kinds(events))
        _,events=b.advance(state,self.settings,{**market,'earlyWarning':withdrawn},
                           True,False,now=now+60000,log=False)
        self.assertNotIn('early-warning-withdrawn',self.kinds(events))
        _,events=b.advance({},self.settings,{**market,'earlyWarning':withdrawn},
                           True,False,now=now+30000,log=False)
        self.assertNotIn('early-warning-withdrawn',self.kinds(events))

    def test_early_warning_dedup_same_side_and_allow_other_side(self):
        now=1800000000000
        def market(side,bar):
            return {**self.market,'direction':'NEUTRAL','dataAt':now,
              'session':{'entryAllowed':True},'earlyWarning':{
                'version':'early-warning-v2','monitoring':True,'available':True,
                'state':'active','direction':side,'signalBarAt':bar,
                'checkedAt':now,'expiresAt':now+600000,
                'comparisonOnly':True,'affectsApproval':False}}
        state,e=b.advance({},self.settings,market('LONG',now-300000),True,False,now=now,log=False)
        self.assertIn('early-warning',self.kinds(e))
        s,e=b.advance(state,self.settings,market('LONG',now-30000),True,False,now=now+30000,log=False)
        self.assertNotIn('early-warning',self.kinds(e))
        _,e=b.advance(s,self.settings,market('SHORT',now-30000),True,False,now=now+30000,log=False)
        self.assertIn('early-warning',self.kinds(e))

    def test_general_without_trade_and_switch_off(self):
        s,e=b.advance({},self.settings,self.market,True,False,now=0)
        self.assertEqual(e,[])
        s,e=b.advance(s,self.settings,{**self.market,'dataAt':self.market['dataAt']+30000},True,False,now=30000)
        self.assertEqual(self.kinds(e),['signal-change']);self.assertNotIn('trade',s)
        self.assertEqual(b.advance(s,self.settings,self.market,True,False)[1],[])
        self.assertEqual(b.advance({},self.settings,self.market,False,False)[1],[])
    def test_trade_identity_and_validation(self):
        s,_=b.advance({},self.settings,{**self.market,'price':120},False,True)
        new=copy.deepcopy(self.settings);new['trade']['tradeId']='b'
        state,_=b.advance(s,new,self.market,False,True)
        self.assertEqual(state['trade']['stop'],90)
        with self.assertRaises(ValueError):b.config({'trade':{**new['trade'],'instrument':'GC=F'}})
        with self.assertRaises(ValueError):b.config({'trade':{**new['trade'],'initialRisk':0}})
    def test_target_extension_persists_and_protects_profit(self):
        self.settings['trade']['target']=120
        m={**self.market,'price':121,'macd':2,'signal':1,'suggestedTarget':140,'analysisBarAt':1000}
        state,events=b.advance({},self.settings,m,False,True)
        self.assertIn('target-extension',self.kinds(events))
        self.assertNotIn('target',self.kinds(events))
        self.assertEqual(state['trade']['target'],140)
        self.assertGreaterEqual(state['trade']['stop'],110)
        # An old browser snapshot cannot lower the persisted target or repeat it.
        again,events=b.advance(state,self.settings,m,False,True)
        self.assertEqual(again['trade']['target'],140)
        self.assertEqual(events,[])
        # Same closed bar cannot extend again even if its spot moves.
        _,events=b.advance(state,self.settings,{**m,'price':141,'suggestedTarget':160},False,True)
        self.assertNotIn('target-extension',self.kinds(events))
        _,events=b.advance(state,self.settings,{**m,'price':141,'suggestedTarget':160,'analysisBarAt':2000},False,True)
        self.assertIn('target-extension',self.kinds(events))

    def test_target_extension_requires_fresh_strong_confirmed_continuation(self):
        self.settings['trade']['target']=120
        m={**self.market,'price':121,'macd':2,'signal':1,'suggestedTarget':140,'analysisBarAt':1000}
        for change in ({'priceFresh':False},{'ready':False},{'direction':'SHORT'},{'mtf':'NEUTRAL'},{'macd':0},{'score':60},{'suggestedTarget':122},{'analysisBarAt':None}):
            _,events=b.advance({},self.settings,{**m,**change},False,True)
            self.assertNotIn('target-extension',self.kinds(events),change)

    def test_short_target_moves_lower_while_product_eur_target_rises(self):
        product=dict(isin='DE000FG4JXV7',direction='SHORT',simpleSpotTurbo=True,referenceConfirmed=True,currency='EUR',bid=20,goldReference=100,fxReference=.9,fxScenario=.9,ratio=.1,strike=160,ko=160,entry=21,quantity=10,source='fixture',referenceAt='02/10/2026 15:04')
        self.settings['trade'].update(dir='SHORT',stop=110,target=80,product=product)
        self.settings=b.config(self.settings)
        m={**self.market,'price':79,'direction':'SHORT','mtf':'SHORT','score':20,'macd':-2,'signal':-1,'suggestedTarget':60,'analysisBarAt':1000}
        state,events=b.advance({},self.settings,m,False,True)
        self.assertEqual(state['trade']['target'],60)
        self.assertLessEqual(state['trade']['stop'],90)
        extension=next(e for e in events if e['data']['eventKind']=='target-extension')
        self.assertIn('23.6000 EUR/Stück',extension['body'])
        self.assertIn(product['isin'],extension['body']);self.assertIn(product['referenceAt'],extension['body'])
        self.assertIn('geschätzt',extension['body'])
        self.assertIsNone(b.product_price(product,160))
        with self.assertRaises(ValueError):b.product_model({**product,'direction':'LONG'},'SHORT')
        with self.assertRaises(ValueError):b.product_model({**product,'ratio':0},'SHORT')

    def test_actual_dashboard_runtime_and_missing_data(self):
        import time,math
        now=int(time.time()*1000);bars={}
        for tf,step in [('5m',300000),('15m',900000),('1h',3600000),('4h',14400000)]:
            end=now//step*step
            bars[tf]=[dict(openTime=end-(240-i)*step,open=4000+i*.1,high=4004+i*.1,low=3996+i*.1,close=4000+i*.1+math.sin(i/8),instrument='XAU/USD',isOpen=False) for i in range(240)]
        from datetime import datetime,timezone
        bundle={'spots':{'xaus':4024,'is_genuine_xauusd_spot':True,'spot_price_as_of':datetime.now(timezone.utc).isoformat()},'history':{'bars_by_tf':bars}}
        result=b.analyze(bundle,self.settings)
        self.assertTrue(result['ready']);self.assertTrue(result['priceFresh']);self.assertIn('score',result)
        self.assertFalse(b.analyze({},self.settings)['ready'])
        for update in ({'is_genuine_xauusd_spot':False}, {'spot_error':'offline'},
                       {'spot_price_as_of':datetime.fromtimestamp(time.time()-61,timezone.utc).isoformat()}):
            bad={**bundle,'spots':{**bundle['spots'],**update}}
            self.assertFalse(b.analyze(bad,self.settings)['priceFresh'])


class BackgroundDelivery(PushMonitorTests):
    def test_delayed_test_is_persisted_and_authenticated(self):
        db,conn=self.connection();conn.execute.return_value.fetchone.return_value=(True,False)
        with patch.object(push_server,'db',db),patch.object(push_server,'PUSH_SERVICE_TOKEN','test-token'),patch.object(push_server,'webpush') as send:
            self.assertEqual(self.request('/test-background',{'endpoint':'fixture'},'wrong')[0],401)
            status,result=self.request('/test-background',{'endpoint':'fixture'})
            self.assertEqual(status,200);self.assertGreater(result['dueAt'],push_server.time.time()*1000)
            send.assert_not_called()
    def test_trigger_messages_use_real_rules(self):
        for stage,kind in ((0,'target'),(1,'stop-hit')):
            message=push_server.trigger_test_message(stage,1800000000000)
            self.assertEqual(message['data']['eventKind'],kind)
            self.assertTrue(message['data']['test'])
            self.assertTrue(message['title'].startswith('TEST'))

    def test_second_early_push_cannot_replace_existing_pending_test(self):
        now=int(push_server.time.time()*1000)
        db,conn=self.connection()
        conn.execute.return_value.fetchone.return_value=(
            True,False,{'kind':'general','scenario':'early-long','dueAt':now+30000})
        with patch.object(push_server,'db',db),patch.object(push_server,'PUSH_SERVICE_TOKEN','test-token'),patch.object(push_server,'webpush') as send:
            status, result=self.request('/test-background',{'endpoint':'fixture','scenario':'early-short'})
            self.assertEqual(status,409)
            self.assertTrue(result['retryable'])
            self.assertFalse(any('SET pending_test=' in call.args[0] for call in conn.execute.call_args_list))
            conn.commit.assert_not_called()
            send.assert_not_called()

    def test_expired_early_push_may_be_replaced_explicitly(self):
        now=int(push_server.time.time()*1000)
        db,conn=self.connection()
        conn.execute.return_value.fetchone.return_value=(
            True,False,{'kind':'general','scenario':'early-long','dueAt':now-180000})
        with patch.object(push_server,'db',db),patch.object(push_server,'PUSH_SERVICE_TOKEN','test-token'):
            status, result=self.request('/test-background',{'endpoint':'fixture','scenario':'early-short'})
            self.assertEqual(status,200)
            self.assertGreater(result['dueAt'],now)
            saved=[call for call in conn.execute.call_args_list if 'SET pending_test=' in call.args[0]]
            self.assertEqual(len(saved),1)
            self.assertEqual(json.loads(saved[0].args[1][0])['scenario'],'early-short')

    def test_failed_early_push_is_not_marked_delivered_or_consumed(self):
        now=int(push_server.time.time()*1000)
        pending={'kind':'general','scenario':'early-long','dueAt':now-1}
        db,conn=self.connection()
        conn.execute.return_value.fetchall.return_value=[(1,{},pending,True,False)]
        with patch.object(push_server,'db',db),patch.object(push_server,'vapid',return_value='fixture'),patch.object(
                push_server,'webpush',side_effect=push_server.WebPushException('fixture')):
            push_server.deliver_background_tests()
        self.assertFalse(any('UPDATE subscriptions SET pending_test=' in c.args[0]
                             or 'pending_test=NULL' in c.args[0] for c in conn.execute.call_args_list))

    def test_early_warning_templates_are_synthetic_only(self):
        for side in ('LONG','SHORT'):
            with self.subTest(side=side):
                message=push_server.early_warning_test_message(side,1800000000000)
                self.assertEqual(message['title'],'TEST · '+side+'-Frühwarnung')
                data=message['data']
                self.assertEqual(data['kind'],'general')
                self.assertEqual(data['eventKind'],'early-warning-test')
                self.assertEqual(data['direction'],side)
                self.assertTrue(data['test'])
                self.assertTrue(data['synthetic'])
                self.assertTrue(data['comparisonOnly'])
                self.assertFalse(data['affectsApproval'])
                self.assertNotIn('isin',json.dumps(message).lower())
                self.assertIn('Keine echte Goldbewegung',message['body'])
                self.assertIn('keine Order',message['body'])
        with self.assertRaises(ValueError):
            push_server.early_warning_test_message('NEUTRAL',1800000000000)

    def test_only_registered_general_push_can_schedule_early_warning_tests(self):
        for side in ('early-long','early-short'):
            db,conn=self.connection()
            conn.execute.return_value.fetchone.return_value=(True,False)
            with patch.object(push_server,'db',db),patch.object(push_server,'PUSH_SERVICE_TOKEN','test-token'),patch.object(push_server,'webpush') as send:
                status,response=self.request('/test-background',{'endpoint':'fixture','scenario':side})
                self.assertEqual(status,200)
                self.assertGreater(response['dueAt'],push_server.time.time()*1000)
                saved=[x for x in conn.execute.call_args_list if 'SET pending_test=' in x.args[0]]
                self.assertEqual(len(saved),1)
                pending=json.loads(saved[0].args[1][0])
                self.assertEqual(pending['scenario'],side)
                self.assertEqual(pending['kind'],'general')
                self.assertNotIn('trade',pending)
                send.assert_not_called()
            db,conn=self.connection()
            conn.execute.return_value.fetchone.return_value=(False,True)
            with patch.object(push_server,'db',db),patch.object(push_server,'PUSH_SERVICE_TOKEN','test-token'):
                self.assertEqual(self.request('/test-background',{'endpoint':'fixture','scenario':side})[0],400)
                self.assertFalse(any('SET pending_test=' in x.args[0] for x in conn.execute.call_args_list))

    def test_invalid_early_warning_test_is_rejected_before_database_access(self):
        db,conn=self.connection()
        with patch.object(push_server,'db',db),patch.object(push_server,'PUSH_SERVICE_TOKEN','test-token'):
            self.assertEqual(self.request('/test-background',{'endpoint':'fixture','scenario':'buy-gold'})[0],400)
            conn.execute.assert_not_called()

    def test_delayed_early_warning_delivers_only_general_test_without_trade(self):
        for side in ('early-long','early-short'):
            db,conn=self.connection()
            due=int(push_server.time.time()*1000)-1
            conn.execute.return_value.fetchall.return_value=[(1,{},dict(kind='general',scenario=side,dueAt=due),True,False)]
            with patch.object(push_server,'db',db),patch.object(push_server,'vapid',return_value='fixture'),patch.object(push_server,'webpush') as send:
                push_server.deliver_background_tests()
                send.assert_called_once()
                msg=json.loads(send.call_args.kwargs['data'])
                self.assertEqual(msg['title'],'TEST · '+('LONG' if side=='early-long' else 'SHORT')+'-Frühwarnung')
                self.assertEqual(msg['data']['kind'],'general')
                self.assertTrue(msg['data']['test'])
                self.assertFalse(msg['data']['affectsApproval'])
                self.assertTrue(any('pending_test=NULL' in c.args[0] for c in conn.execute.call_args_list))
            db,conn=self.connection()
            conn.execute.return_value.fetchall.return_value=[(1,{},dict(kind='general',scenario=side,dueAt=due),False,True)]
            with patch.object(push_server,'db',db),patch.object(push_server,'vapid',return_value='fixture'),patch.object(push_server,'webpush') as send:
                push_server.deliver_background_tests()
                send.assert_not_called()
                self.assertTrue(any('pending_test=NULL' in c.args[0] for c in conn.execute.call_args_list))

    def test_target_schedules_stop_without_touching_real_trade(self):
        db,conn=self.connection()
        pending=dict(kind='general',scenario='stop-target',stage=0,dueAt=int(push_server.time.time()*1000)-1)
        conn.execute.return_value.fetchall.return_value=[(1,{},pending,True,False)]
        with patch.object(push_server,'db',db),patch.object(push_server,'vapid',return_value='fixture'),patch.object(push_server,'webpush') as send:
            push_server.deliver_background_tests()
            self.assertEqual(json.loads(send.call_args.kwargs['data'])['data']['eventKind'],'target')
            updates=[c for c in conn.execute.call_args_list if c.args[0].startswith('UPDATE')]
            self.assertEqual(len(updates),1)
            self.assertIn('SET pending_test=',updates[0].args[0])
            self.assertEqual(json.loads(updates[0].args[1][0])['stage'],1)

    def test_delayed_delivery_needs_no_open_browser(self):
        db,conn=self.connection();conn.execute.return_value.fetchall.return_value=[(1,{},dict(kind='general',dueAt=int(push_server.time.time()*1000)-1),True,False)]
        with patch.object(push_server,'db',db),patch.object(push_server,'vapid',return_value='fixture'),patch.object(push_server,'webpush') as send:
            push_server.deliver_background_tests();send.assert_called_once()
            self.assertTrue(json.loads(send.call_args.kwargs['data'])['data']['test'])
            self.assertTrue(any('pending_test=NULL' in c.args[0] for c in conn.execute.call_args_list))

    def test_background_failure_keeps_checkpoint_and_success_persists(self):
        db,conn=self.connection();settings=b.config({})
        conn.execute.return_value.fetchall.return_value=[(1,{},True,False,False,settings,{'signalPending':{'direction':'LONG','since':0,'dataAt':1}},None,None)]
        market={'ready':True,'priceFresh':True,'direction':'LONG','mtf':'LONG','dataAt':1800000000000}
        with patch.object(push_server.rule_learning,'tick'),patch.object(push_server.rule_learning,'policy',return_value={}),patch.object(push_server,'db',db),patch.object(push_server.background_push,'analyze',return_value=market),patch.object(push_server,'vapid',return_value='x'),patch.object(push_server,'webpush',side_effect=push_server.WebPushException('fail')):
            self.assertEqual(push_server.run_background({}),0)
            self.assertFalse(any('UPDATE subscriptions SET background_state' in c.args[0] for c in conn.execute.call_args_list))
        with patch.object(push_server.rule_learning,'tick'),patch.object(push_server.rule_learning,'policy',return_value={}),patch.object(push_server,'db',db),patch.object(push_server.background_push,'analyze',return_value=market),patch.object(push_server,'vapid',return_value='x'),patch.object(push_server,'webpush'):
            self.assertEqual(push_server.run_background({}),1)
            self.assertTrue(any('UPDATE subscriptions SET background_state' in c.args[0] for c in conn.execute.call_args_list))

if __name__=='__main__':unittest.main()

class IntradayEndTests(unittest.TestCase):
 def test_daily_reminder_once_even_without_prices(self):
  settings=b.config({'trade':{'active':True,'tradeId':'end','instrument':'XAU/USD','dir':'LONG','entry':100,'stop':90,'initialRisk':10}})
  market={'ready':False,'priceFresh':False,'session':{'closeReminder':True,'date':'2026-10-05'}}
  state,events=b.advance({},settings,market,False,True)
  self.assertIn('intraday-end',[e['data']['eventKind'] for e in events])
  self.assertEqual(b.advance(state,settings,market,False,True)[1],[])
  self.assertEqual(b.advance({},settings,market,False,False)[1],[])

class DisconnectedHttpTests(unittest.TestCase):
    def test_closed_socket_is_not_retried_as_an_internal_push_failure(self):
        from unittest.mock import Mock
        for stage in ('end_headers','write'):
            for error in (BrokenPipeError(),ConnectionResetError()):
                h=Mock();h.headers={}
                getattr(h if stage=='end_headers' else h.wfile,stage).side_effect=error
                push_server.send_json(h,200,{'ok':True})
                h.send_response.assert_called_once_with(200)
                self.assertTrue(h.close_connection)
        h=Mock();h.headers={};h.wfile.write.side_effect=ValueError('real bug')
        with self.assertRaises(ValueError):push_server.send_json(h,200,{'ok':True})

    def test_request_disconnect_does_not_generate_second_response(self):
        from unittest.mock import Mock
        h=object.__new__(push_server.Handler);h.path='/decision-audit/read';h.headers={'X-Bob-Push-Token':'test'}
        with patch.object(push_server,'PUSH_SERVICE_TOKEN','test'),patch.object(push_server,'json_body',side_effect=ConnectionResetError()),patch.object(push_server,'send_json') as send:
            h.do_POST();send.assert_not_called();self.assertTrue(h.close_connection)


    def test_database_timeout_returns_retryable_service_unavailable(self):
        h=object.__new__(push_server.Handler);h.path='/decision-audit/read';h.headers={'X-Bob-Push-Token':'test'}
        with patch.object(push_server,'PUSH_SERVICE_TOKEN','test'),patch.object(push_server,'json_body',return_value={}),patch.object(push_server,'db',side_effect=push_server.psycopg.errors.QueryCanceled('statement timeout')),patch.object(push_server,'send_json') as send:
            h.do_POST()
            self.assertEqual(send.call_args.args[1],503)
            self.assertTrue(send.call_args.args[2]['retryable'])


class AuditOriginRouteTests(unittest.TestCase):
    def test_route_preserves_screenshot_provenance_but_forces_audit_writer(self):
        from unittest.mock import MagicMock
        for mode, expected in [('simulation-sync', 'degiro-screenshot'), (None, 'browser')]:
            with self.subTest(mode=mode):
                payload={'origin':'degiro-screenshot','mode':mode}
                h=object.__new__(push_server.Handler)
                h.path='/decision-audit/write';h.headers={'X-Bob-Push-Token':'test'}
                conn=MagicMock()
                with patch.object(push_server,'PUSH_SERVICE_TOKEN','test'), patch.object(push_server,'json_body',return_value=payload), patch.object(push_server,'db',return_value=conn), patch.object(push_server.decision_audit,'handle',return_value={'ok':True}) as handle, patch.object(push_server,'send_json') as send:
                    h.do_POST()
                    self.assertEqual(handle.call_args.args[2]['origin'],expected)
                    self.assertEqual(send.call_args.args[1],200)

    def test_non_object_payload_is_rejected_before_database_access(self):
        h=object.__new__(push_server.Handler)
        h.path='/decision-audit/write';h.headers={'X-Bob-Push-Token':'test'}
        with patch.object(push_server,'PUSH_SERVICE_TOKEN','test'), patch.object(push_server,'json_body',return_value=[]), patch.object(push_server,'db') as db, patch.object(push_server,'send_json') as send:
            h.do_POST()
            db.assert_not_called()
            self.assertEqual(send.call_args.args[1],400)
