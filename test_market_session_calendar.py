import unittest
from datetime import datetime
from zoneinfo import ZoneInfo

import market_session_calendar as c


class MarketCalendarTests(unittest.TestCase):
    tz = ZoneInfo('Europe/Zurich')

    def test_verified_2026_holiday_warning_is_not_an_automatic_closure(self):
        for month, day in [(1,19),(4,3),(5,25),(6,19),(9,7),(11,26),(12,25)]:
            with self.subTest(date=(month,day)):
                warning=c.advisory(datetime(2026,month,day,12,tzinfo=self.tz))
                self.assertIsNotNone(warning)
                self.assertFalse(warning['confirmedClosed'])
                self.assertIn('Sonderhandelszeiten',warning['note'])
                self.assertIn('cmegroup.com',warning['sourceUrl'])

    def test_columbus_day_is_a_venue_warning_not_gold_spot_halt(self):
        warning=c.advisory(datetime(2026,10,12,0,20,tzinfo=self.tz))
        self.assertIsNotNone(warning)
        self.assertFalse(warning['confirmedClosed'])
        self.assertIn('Columbus Day',warning['name'])
        self.assertIsNone(c.advisory(datetime(2026,10,13,0,20,tzinfo=self.tz)))

    def test_unknown_future_dates_do_not_invent_closed_markets(self):
        self.assertIsNone(c.advisory(datetime(2027,10,12,12,tzinfo=self.tz)))
        with self.assertRaises(ValueError):
            c.advisory(datetime(2026,10,12))


    def test_thanksgiving_provider_closure_pauses_forward_count_not_history(self):
        now=datetime(2026,11,27,21,0,tzinfo=self.tz)
        row=dict(symbol='XAUUSD',marketState='closed',stale=True,
                 lastQuoteAt='2026-11-27T19:44:59Z')
        result=c.biquote_counting_status(row,now)
        self.assertTrue(result['countingPaused'])
        self.assertEqual(result['expectedNewHours'],0)
        self.assertFalse(result['historicalGapVerified'])
        self.assertFalse(result['tradeApproved'])

    def test_only_fresh_open_provider_observation_resumes(self):
        now=datetime(2026,11,30,8,0,tzinfo=self.tz)
        row=dict(symbol='XAUUSD',marketState='open',stale=False,
                 lastQuoteAt='2026-11-30T06:59:59Z')
        self.assertFalse(c.biquote_counting_status(row,now)['countingPaused'])
        for patch in [dict(stale=True),dict(symbol='EURUSD'),dict(lastQuoteAt='2026-11-30T06:00:00Z'),
                      dict(lastQuoteAt='2026-11-30T07:00:01Z'),dict(marketState='unknown')]:
            self.assertIsNone(c.biquote_counting_status(dict(row,**patch),now)['countingPaused'])
        self.assertIsNone(c.biquote_counting_status(None,now)['countingPaused'])

    def test_worker_pause_counts_original_hours_and_resumes_without_mutation(self):
        from unittest.mock import patch
        from types import SimpleNamespace
        import candle_reliability as r
        now=datetime(2026,11,27,21,0,tzinfo=self.tz).timestamp()
        rows=[dict(openTime=int(now*1000)-7200000)]
        closed=dict(symbol='XAUUSD',marketState='closed',stale=True,lastQuoteAt='2026-11-27T19:44:59Z')
        later=now+300
        opened=dict(symbol='XAUUSD',marketState='open',stale=False,lastQuoteAt='2026-11-27T20:04:59Z')
        with patch.object(r,'_ROWS',{'biquote/1h':rows}),patch.object(r,'_HOUR_COUNT_STATE',None),patch.object(r,'_HOUR_COUNT_ATTEMPT',None):
            from unittest.mock import Mock
            server=SimpleNamespace(fetch_json=Mock(side_effect=[closed,opened]))
            r.refresh_hour_count(server,now=now)
            r.refresh_hour_count(server,now=now+30)
            self.assertEqual(server.fetch_json.call_count,1)
            snapshot=r.hourly_count_snapshot(now)
            self.assertTrue(snapshot['countingPaused'])
            self.assertEqual(snapshot['archivedClosedHours'],1)
            r.refresh_hour_count(server,now=later)
            self.assertFalse(r.hourly_count_snapshot(later)['countingPaused'])
            self.assertEqual(r.hourly_count_snapshot(later)['archivedClosedHours'],1)
            self.assertIsNone(r.hourly_count_snapshot(later+331)['countingPaused'])
            self.assertEqual(rows,[dict(openTime=int(now*1000)-7200000)])

if __name__=='__main__': unittest.main()
