"""EMA200 warmup from dated historical XAU/USD candles; no change to entry gates."""
import time
import unittest
from unittest.mock import patch

import server

HOUR_MS = 3600000


def candle_series(count, *, step=HOUR_MS, value=4300):
    # The most recent candle is fully closed in the present source hour.
    now_ms = int(time.time() * 1000)
    last = now_ms // step * step - step
    return [dict(openTime=last - (count - i - 1) * step,
                 open=value + i * 0.03, high=value + i * 0.03 + 1,
                 low=value + i * 0.03 - 1, close=value + i * 0.03 + 0.2,
                 isOpen=False, instrument='XAU/USD',
                 source='test provider') for i in range(count)]


def xaus_points(rows):
    return [dict(t=row['openTime'] // 1000, o=row['open'], h=row['high'],
                 l=row['low'], c=row['close']) for row in rows]


class EMA200HistoryWarmupTests(unittest.TestCase):
    def setUp(self):
        server._ema_backfill_attempted.clear()
        server._ema_backfill_series.clear()
        server._dmi_hourly_cache.clear()
        server._technical_history.clear()

    def test_newer_confirmed_aggregate_is_not_replaced_by_older_native(self):
        now = 1800000000
        step = 1800000
        last = int(now * 1000) // step * step - step
        derived = [dict(openTime=last - (120 - i - 1) * step,
                        open=4300, high=4301, low=4299, close=4300,
                        isOpen=False, providerIsOpen=False, instrument='XAU/USD',
                        source='single provider') for i in range(120)]
        native = [dict(b, source='native') for b in derived[:-1]]
        # Both are fresh under existing policy, but only the aggregate
        # contains the latest completed half-hour.
        self.assertTrue(server.technical_history_fresh(native, 30, now))
        self.assertEqual(server.prefer_native_history(native, derived, 30, now), derived)
        same_clock = [dict(b, source='native') for b in derived]
        self.assertEqual(server.prefer_native_history(same_clock, derived, 30, now), same_clock)
        for invalid in (
                derived[-99:],
                [*derived[:-1], dict(derived[-1], source='another provider')],
                [dict(b, source='aggregate · mixed sources') for b in derived],
                [*derived[:-1], dict(derived[-1], estimated=True)],
                [*derived[:-1], dict(derived[-1], providerIsOpen=True)],
                [*derived[:-1], dict(derived[-1], isOpen=True)],
                [*derived[:-1], dict(derived[-1], instrument='GC=F')],
                derived[:-2] + derived[-1:]):
            self.assertEqual(server.prefer_native_history(native, invalid, 30, now), native)

    def test_aligned_four_hour_aggregate_supplies_missing_ema_context(self):
        dated = candle_series(201, step=4 * HOUR_MS)
        native = [dict(row, source='native') for row in dated[-180:]]
        self.assertIs(server.prefer_native_history(native, dated, 240), dated)
        self.assertIs(server.prefer_native_history(native, dated[:-1], 240), native)
        self.assertIs(server.prefer_native_history(native, dated[-199:], 240), native)
        mixed = [dict(dated[0], source='different'), *dated[1:]]
        self.assertIs(server.prefer_native_history(native, mixed, 240), native)
        complete = [dict(row, source='native') for row in dated]
        self.assertIs(server.prefer_native_history(complete, dated, 240), complete)

    # Freeze at a midweek clock: the missing bar must not be the permitted
    # New York 17:00 daily maintenance break (CI wall-clock dependent).
    @patch.object(server.time, 'time', return_value=1796214600)
    def test_dmi_alternative_reuses_bounded_cache_without_network_or_mutation(self, _clock):
        native = [dict(b, source='biquote · XAU/USD Broker/MT5') for b in candle_series(100)]
        alternate = [dict(b, source='XAUS · datierte XAU/USD-Historie') for b in candle_series(100)]
        server._ema_backfill_series['1h'] = alternate
        with patch.object(server, 'fetch_json', side_effect=AssertionError('No additional request')) as fetch:
            self.assertEqual(server.dmi_hourly_alternative(native), [])
            gap = native[:-18] + native[-17:]
            result = server.dmi_hourly_alternative(gap)
            self.assertEqual(len(result), 64)
            self.assertEqual(result[-1]['openTime'], alternate[-1]['openTime'])
            result[-1]['close'] = 1
            self.assertNotEqual(alternate[-1]['close'], 1)
            server._ema_backfill_series['1h'] = alternate[:-2]
            self.assertEqual(server.dmi_hourly_alternative(gap), [])
            fetch.assert_not_called()

    @patch.object(server.time, 'time', return_value=1796214600)
    def test_dmi_gap_refreshes_alternate_without_replacing_native(self, _clock):
        native = [dict(b, source='biquote · XAU/USD Broker/MT5') for b in candle_series(240)]
        native.pop(-18)
        full = candle_series(64,value=4320)
        with patch.object(server.technical_candles,'fetch',return_value=native), \
             patch.object(server,'fetch_json',return_value={'points':xaus_points(full)}) as provider:
            first = server.fetch_technical_history('1h','3mo')
            second = server.fetch_technical_history('1h','3mo')
        self.assertEqual(first,native)
        self.assertEqual(second,native)
        self.assertEqual(provider.call_count,1)
        self.assertEqual(len(server.dmi_hourly_alternative(native)),64)
        self.assertEqual(server._ema_backfill_series,{})
        self.assertEqual(server._technical_history['1h'],native)

    @patch.object(server.time, 'time', return_value=1796214600)
    def test_dmi_gap_failed_refresh_is_rate_limited_and_retains_native(self, _clock):
        native = [dict(b,source='biquote · XAU/USD Broker/MT5') for b in candle_series(240)]
        native.pop(-18)
        now = time.time()
        with patch.object(server.time,'time',return_value=now), \
             patch.object(server.technical_candles,'fetch',return_value=native), \
             patch.object(server,'fetch_json',side_effect=OSError('unavailable')) as provider:
            self.assertEqual(server.fetch_technical_history('1h','3mo'),native)
            with patch.object(server.time,'time',return_value=now+299):
                server._refresh_dmi_hourly_if_needed(native)
            self.assertEqual(provider.call_count,1)
            with patch.object(server.time,'time',return_value=now+300):
                server._refresh_dmi_hourly_if_needed(native)
            self.assertEqual(provider.call_count,2)
        self.assertEqual(server._dmi_hourly_cache,[])

    def test_hourly_ema_recovery_from_actual_half_hours(self):
        native = candle_series(168)
        half_hours = candle_series(450, step=HOUR_MS // 2)
        recovered = server.recover_hourly_context(native, half_hours)
        self.assertTrue(server._ema_history_sufficient(recovered, 60))
        last = [b for b in recovered if not b['isOpen']][-1]
        pair = [b for b in half_hours if last['openTime'] <= b['openTime'] < last['openTime'] + HOUR_MS]
        self.assertEqual(len(pair), 2)
        self.assertEqual(last['open'], pair[0]['open'])
        self.assertEqual(last['close'], pair[-1]['close'])
        for invalid in (half_hours[-399:], half_hours[:-6],
                        [dict(b, estimated=True) for b in half_hours],
                        [dict(b, source=str(i % 2)) for i, b in enumerate(half_hours)],
                        [dict(b, providerIsOpen=True) for b in half_hours]):
            self.assertIs(server.recover_hourly_context(native, invalid), native)
        self.assertIs(server.recover_hourly_context(recovered, half_hours), recovered)

    def test_stalled_five_minute_feed_recovers_from_confirmed_minutes(self):
        minutes = candle_series(1000, step=60000)
        stale = candle_series(220, step=300000)
        for row in stale:
            row['openTime'] -= 1200000
        server._technical_history['1m'] = minutes
        with patch.object(server.technical_candles, 'fetch', return_value=stale), \
             patch.object(server, 'fetch_json', side_effect=AssertionError('No network needed')):
            result = server.fetch_technical_history('5m', '5d')
        self.assertTrue(server._ema_history_sufficient(result, 5, minimum=100))
        self.assertEqual({b['source'] for b in result}, {'test provider'})
        last = [b for b in result if not b['isOpen']][-1]
        original = [b for b in minutes if last['openTime'] <= b['openTime'] < last['openTime']+300000]
        self.assertEqual(len(original), 5)
        self.assertEqual(last['high'], max(b['high'] for b in original))
        self.assertEqual(last['close'], original[-1]['close'])

    def test_minute_recovery_rejects_mixed_sources_and_unconfirmed_closes(self):
        for mixed in (True, False):
            server._technical_history.clear()
            minutes = candle_series(1000, step=60000)
            if mixed:
                minutes[-1]['source'] = 'different provider'
            else:
                for row in minutes:
                    row['isOpen'] = True
                    row['providerIsOpen'] = True
            server._technical_history['1m'] = minutes
            with patch.object(server.technical_candles, 'fetch', return_value=[]), \
                 patch.object(server, 'fetch_json', return_value={'points': []}) as fetch:
                with self.assertRaises(RuntimeError):
                    server.fetch_technical_history('5m', '5d')
            self.assertTrue(fetch.called, 'Invalid minute data must not bypass fallback')

    def test_fresh_170_hours_fetches_full_240_hours_without_splicing(self):
        short = candle_series(170)
        full = candle_series(240, value=4320)
        with patch.object(server.technical_candles, 'fetch', return_value=short), \
             patch.object(server, 'fetch_json', return_value={'points': xaus_points(full)}) as provider:
            result = server.fetch_technical_history('1h', '3mo')
            second = server.fetch_technical_history('1h', '3mo')
        self.assertEqual(len(result), 240)
        self.assertEqual(result[0]['close'], full[0]['close'])
        self.assertEqual([b['source'] for b in result], ['XAUS · datierte XAU/USD-Historie'] * 240)
        self.assertTrue(server._ema_history_sufficient(result, 60))
        self.assertEqual(server._ema([b['close'] for b in result], 200),
                         server._ema([b['close'] for b in second], 200))
        self.assertEqual(provider.call_count, 1, 'The alternate must be rate-limited')
        self.assertEqual(len(second), 240)

    def test_fresh_97_bar_history_recovers_with_150_real_bars(self):
        short = candle_series(97, step=900000)
        full = candle_series(150, step=900000, value=4270)
        with patch.object(server.technical_candles, 'fetch', return_value=short), \
             patch.object(server, 'fetch_json', return_value={'points': xaus_points(full)}) as provider:
            result = server.fetch_technical_history('15m', '5d')
        self.assertEqual(len(result), 150)
        self.assertTrue(server._ema_history_sufficient(result, 15, minimum=100))
        self.assertFalse(server._ema_history_sufficient(result, 15))
        self.assertEqual({b['source'] for b in result}, {'XAUS · datierte XAU/USD-Historie'})
        provider.assert_called_once()

    def test_incomplete_fresh_history_retries_after_30_seconds(self):
        now = time.time()
        short = candle_series(97, step=900000)
        with patch.object(server.time, 'time', return_value=now), \
             patch.object(server, 'fetch_json', return_value={'points': []}) as fetch:
            self.assertEqual(server._ema200_history_backfill('15m', '5d', short), short)
            with patch.object(server.time, 'time', return_value=now + 29):
                server._ema200_history_backfill('15m', '5d', short)
            self.assertEqual(fetch.call_count, 1)
            with patch.object(server.time, 'time', return_value=now + 30):
                server._ema200_history_backfill('15m', '5d', short)
            self.assertEqual(fetch.call_count, 2)

    def test_same_clock_complete_aggregate_recovers_97_bar_native(self):
        full = candle_series(120, step=900000)
        short = [dict(b, source='native') for b in full[-97:]]
        self.assertIs(server.prefer_native_history(short, full, 15), full)
        self.assertIs(server.prefer_native_history(short, full[-99:], 15), short)
        mixed = [dict(full[0], source='other'), *full[1:]]
        self.assertIs(server.prefer_native_history(short, mixed, 15), short)
        self.assertIs(server.prefer_native_history(short, full[:-1], 15), short)

    def test_fresh_195_fifteen_minute_bars_backfill_without_mixing_sources(self):
        step = 900000
        original = candle_series(195, step=step)
        longer = candle_series(222, step=step, value=4270)
        with patch.object(server.technical_candles, 'fetch', return_value=original), \
             patch.object(server, 'fetch_json', return_value={'points': xaus_points(longer)}) as provider:
            result = server.fetch_technical_history('15m', '5d')
        self.assertEqual(len(result), 222)
        self.assertEqual(result[0]['open'], longer[0]['open'])
        self.assertTrue(server._ema_history_sufficient(result, 15))
        provider.assert_called_once()

    def test_short_history_does_not_block_ema20_ema50_signals(self):
        short = candle_series(170)
        self.assertFalse(server._ema_history_sufficient(short, 60))
        checked = server._mtf_score(short, '1h')
        self.assertTrue(checked['available'])
        self.assertTrue(checked['fresh'])
        self.assertEqual(checked['bars'], 170)

    def test_unavailable_or_short_fallback_leaves_valid_original(self):
        short = candle_series(170)
        with patch.object(server.technical_candles, 'fetch', return_value=short), \
             patch.object(server, 'fetch_json', return_value={'points': xaus_points(candle_series(180))}):
            r = server.fetch_technical_history('1h', '3mo')
        self.assertEqual(len(r), 170)
        self.assertFalse(server._ema_history_sufficient(r, 60))
        self.assertFalse(server._ema_backfill_series)
        with patch.object(server.technical_candles, 'fetch', return_value=short), \
             patch.object(server, 'fetch_json', side_effect=OSError('provider unavailable')):
            server._ema_backfill_attempted.clear()
            r = server.fetch_technical_history('1h', '3mo')
        self.assertEqual(len(r), 170)

    def test_rejects_other_instrument_or_old_last_source_clock(self):
        short = candle_series(170)
        wrong = candle_series(220)
        for b in wrong:
            b['instrument'] = 'GC=F'
        self.assertFalse(server._ema_history_sufficient(wrong, 60))
        older = candle_series(220)
        for b in older:
            b['openTime'] -= HOUR_MS * 8
        self.assertFalse(server._ema_history_sufficient(older, 60))
        with patch.object(server.technical_candles, 'fetch', return_value=short), \
             patch.object(server, 'normalize_chart_points', return_value=wrong), \
             patch.object(server, 'fetch_json', return_value={'points': xaus_points(wrong)}):
            r = server.fetch_technical_history('1h', '3mo')
        self.assertEqual(len(r), 170)

    def test_current_partial_hour_is_not_a_completed_ema_candle(self):
        rows = candle_series(200)
        rows[-1]['isOpen'] = True
        self.assertFalse(server._ema_history_sufficient(rows, 60))
        bad = candle_series(201)
        bad[-1]['openTime'] = int(time.time() * 1000) // HOUR_MS * HOUR_MS
        server.mark_bar_state(bad, 60)
        self.assertFalse(server._ema_history_sufficient(bad, 60))

    def test_200_full_current_provider_does_not_request_fallback(self):
        full = candle_series(220)
        with patch.object(server.technical_candles, 'fetch', return_value=full), \
             patch.object(server, 'fetch_json') as provider:
            r = server.fetch_technical_history('1h', '3mo')
        self.assertEqual(r, full)
        provider.assert_not_called()

    def test_native_half_hour_warmup_is_retained_for_deadline_fallback(self):
        full=candle_series(600,step=1800000)
        with patch.object(server.technical_candles,'fetch',return_value=[]),patch.object(server,'fetch_json',return_value={'points':xaus_points(full)}) as fetch:
            result=server.fetch_technical_history('30m','1mo')
        self.assertEqual(len(result),600)
        self.assertEqual(server.retain_technical_history('30m',[]),result)
        self.assertIn('interval=30m',fetch.call_args.args[0])

    def test_four_hour_warmup_from_complete_hourly_candles(self):
        full=candle_series(1200)
        with patch.object(server.technical_candles,'fetch',return_value=candle_series(180,step=14400000)),patch.object(server,'fetch_json',return_value={'points':xaus_points(full)}) as fetch:
            result=server.fetch_technical_history('4h','3mo')
        self.assertGreaterEqual(len(result),299)
        self.assertTrue(server._ema_history_sufficient(result,240))
        self.assertIn('interval=1h',fetch.call_args.args[0])

    def test_stale_minute_fallback_retries_after_30s_not_five_minutes(self):
        now = time.time()
        stale = candle_series(220, step=60000)
        for row in stale:
            row['openTime'] -= 600000
        with patch.object(server.time, 'time', return_value=now), \
             patch.object(server, 'fetch_json', return_value={'points': []}) as fetch:
            self.assertEqual(server._ema200_history_backfill('1m', '5d', stale), stale)
            with patch.object(server.time, 'time', return_value=now+29):
                server._ema200_history_backfill('1m', '5d', stale)
            self.assertEqual(fetch.call_count, 1)
            with patch.object(server.time, 'time', return_value=now+30):
                result = server._ema200_history_backfill('1m', '5d', stale)
            self.assertEqual(fetch.call_count, 2)
            self.assertEqual(result, stale)
            self.assertFalse(server.technical_history_fresh(result, 1, now+30))

    def test_confirmed_prefix_survives_shorter_same_source_window(self):
        full=candle_series(300)
        server.retain_technical_history('1h',full)
        self.assertEqual(len(server.retain_technical_history('1h',full[-50:])),300)
        other=[dict(b,source='other') for b in full[-50:]]
        self.assertEqual(len(server.retain_technical_history('1h',other)),50)

    def test_fresh_short_fallback_recovers_stale_feed_without_claiming_ema200(self):
        stale=candle_series(220,step=60000)
        for row in stale:row['openTime']-=600000
        fresh=candle_series(150,step=60000,value=4280)
        with patch.object(server.technical_candles,'fetch',return_value=stale), \
             patch.object(server,'fetch_json',return_value={'points':xaus_points(fresh)}) as fetch:
            result=server.fetch_technical_history('1m','1d')
            cached=server.fetch_technical_history('1m','1d')
        self.assertEqual(len(result),150)
        self.assertEqual(result,cached)
        self.assertTrue(server.technical_history_fresh(result,1))
        self.assertFalse(server._ema_history_sufficient(result,1))
        self.assertTrue(server._mtf_score(result,'1m')['available'])
        self.assertEqual(result[-1]['openTime'],fresh[-1]['openTime'])
        self.assertEqual({b['source'] for b in result},{'XAUS · datierte XAU/USD-Historie'})
        self.assertEqual(fetch.call_count,1)

    def test_short_fallback_still_rejects_invalid_candles(self):
        stale=candle_series(220,step=60000)
        for row in stale:row['openTime']-=600000
        bad=candle_series(150,step=60000)
        bad[-1]['high']=1
        with patch.object(server,'normalize_chart_points',return_value=bad), \
             patch.object(server,'fetch_json',return_value={'points':[{}]}):
            result=server._ema200_history_backfill('1m','1d',stale)
        self.assertEqual(result,stale)


if __name__ == '__main__':
    unittest.main()
