import copy
import math
import unittest

import broker_bridge as broker
import strategy_lab as lab


def candles(n=940):
    """Closed, hourly, single-instrument fictitious OHLC, NOT financial evidence."""
    result = []
    last = 2000.
    for i in range(n):
        delta = 2*math.sin(i*.27) + .6*math.cos(i*.035) + .2
        price = last + delta
        result.append(dict(openTime=1700000000000 + i*3600000,
                           open=last, high=max(price,last)+1,
                           low=min(price,last)-1, close=price,
                           instrument="XAU/USD", isOpen=False))
        last = price
    return result


class WalkForwardResearchTests(unittest.TestCase):
    def test_time_splits_and_no_automatic_approval(self):
        r = lab.run(candles())
        self.assertEqual(r["status"], "evaluated")
        self.assertGreaterEqual(len(r["folds"]), 3)
        self.assertEqual(set(r["outOfSampleByStrategy"]), set(lab.STRATEGIES))
        self.assertFalse(r["approved"])
        self.assertFalse(r["orderExecutionEnabled"])
        for fold in r["folds"]:
            self.assertLess(fold["trainEndMs"], fold["validationStartMs"])
            self.assertLess(fold["validationStartMs"], fold["testStartMs"])
            self.assertLess(fold["testStartMs"], fold["testEndMs"])
            self.assertFalse(fold["selectionUsesTest"])
            self.assertIn(fold["selectedOnValidation"], lab.STRATEGIES)

    def test_future_prices_cannot_change_earlier_fold(self):
        original = candles()
        a = lab.run(original)
        mutated = copy.deepcopy(original)
        first_end = a["folds"][0]["testEndMs"]
        for b in mutated:
            if b["openTime"] > first_end + 2*3600000:
                b["open"] *= 1.2
                b["close"] *= 1.2
                b["high"] = max(b["open"],b["close"])+1
                b["low"] = min(b["open"],b["close"])-1
        b = lab.run(mutated)
        self.assertEqual(a["folds"][0], b["folds"][0])

    def test_missing_and_open_candles_never_invented(self):
        self.assertEqual(lab.run(candles(350))["status"], "insufficient")
        partial = candles(350)
        partial[-1]["isOpen"] = True
        self.assertEqual(lab.run(partial)["closedBars"], 349)
        duplicate = candles(650)
        duplicate.append(dict(duplicate[-1]))
        with self.assertRaises(ValueError):
            lab.run(duplicate)
        mixed = candles(650)
        mixed[2]["instrument"] = "GC=F"
        with self.assertRaises(ValueError):
            lab.run(mixed)
        broken = candles(650)
        broken[2]["high"] = broken[2]["low"]-1
        with self.assertRaises(ValueError):
            lab.run(broken)

    def test_no_trade_across_quote_gap(self):
        rows = candles(600)
        rows[550]["openTime"] += 3600000
        for j in range(551, len(rows)):
            rows[j]["openTime"] += 3600000
        result = lab.run(rows)
        self.assertEqual(result["status"], "evaluated")
        self.assertFalse(result["approved"])

    def test_costs_are_conservative_and_bounded(self):
        with self.assertRaises(ValueError):
            lab.run(candles(), -1)
        zero = lab.run(candles(), 0)
        high = lab.run(candles(), 80)
        self.assertLessEqual(
            high["outOfSampleByStrategy"]["baseline"]["meanFoldNetPct"],
            zero["outOfSampleByStrategy"]["baseline"]["meanFoldNetPct"])
        self.assertFalse(high["evidence"]["productNetValidated"])


class BrokerFailClosedTests(unittest.TestCase):
    def test_official_providers_unconnected(self):
        status = broker.status()
        self.assertEqual({item["id"] for item in status["brokers"]}, {"ibkr", "ig"})
        self.assertFalse(status["executionEnabled"])
        self.assertFalse(status["paperOrders"])
        for item in status["brokers"]:
            adapter = broker.BrokerAdapter(item["id"])
            with self.assertRaises(broker.LiveTradingDisabled):
                adapter.submit_order(isin="DE000FG309G0", quantity=10)
            with self.assertRaises(broker.LiveTradingDisabled):
                adapter.find_contract("DE000FG309G0")
            check = broker.instrument_check(item["id"], "DE000FG309G0")
            self.assertFalse(check["allowed"])
            self.assertIsNone(check["contractId"])

    def test_isin_format_and_checksum(self):
        self.assertEqual(broker.validate_isin("DE000FG309G0"), "DE000FG309G0")
        for value in ("DE000FG309G1", "DE000", "hello", "BE000FG4JXV7"):
            with self.assertRaises(ValueError):
                broker.validate_isin(value)




class ResearchHourlyFallbackTests(unittest.TestCase):
    def test_research_history_fallback_is_bounded_and_source_verified(self):
        import time
        from unittest.mock import patch
        import server
        now_hour = int(time.time() // 3600) * 3600
        def points(count, shift=0):
            return [dict(t=now_hour - (count-i+shift)*3600, o=2000, h=2001,
                         l=1999, c=2000) for i in range(count)]
        direct = server.normalize_chart_points(points(168), 60)
        for row in direct:
            row['source'] = 'biquote · XAU/USD Broker/MT5'
        original = copy.deepcopy(direct)
        for name, payload, health, expected in (
                ('valid', {'points': points(600)}, 'ok', 600),
                ('short', {'points': points(400)}, 'ok', 168),
                ('stale', {'points': points(600, 5)}, 'ok', 168),
                ('bad-health', {'points': points(600)}, 'stale', 168),
                ('unavailable', {}, 'ok', 168)):
            with (
                self.subTest(name=name),
                patch.object(server, 'fetch_technical_history', return_value=direct),
                patch.object(server.strategy_lab_background, 'verified_hourly_research_archive', return_value=None),
                patch.object(server.candle_reliability, 'request', return_value={'rows': []}),
                patch.object(server, 'fetch_json', return_value=payload) as fetch,
                patch('market_review.frame_health', return_value={'state': health}),
                patch.object(server.candle_reliability, 'observe') as observe,
                patch.object(server, 'retain_technical_history') as retain,
            ):
                selected = server.fetch_research_hourly_history('1h', '3mo')
                self.assertEqual(len(selected), expected)
                fetch.assert_called_once()
                self.assertEqual(fetch.call_args.kwargs['retries'], 0)
                self.assertEqual(fetch.call_args.kwargs['timeout'], 8)
                observe.assert_not_called()
                retain.assert_not_called()
                if expected == 600:
                    self.assertTrue(all(b['source']=='XAUS · datierte XAU/USD-Historie'
                                        and b['isOpen'] is False for b in selected))
                else:
                    self.assertIs(selected, direct)
                self.assertEqual(direct, original)

    def test_sufficient_direct_or_verified_archive_avoids_extra_request(self):
        import time
        from unittest.mock import patch
        import server
        end = int(time.time() // 3600) * 3600 * 1000
        direct = [dict(openTime=end-(600-i)*3600000, isOpen=False)
                  for i in range(600)]
        with patch.object(server, 'fetch_technical_history', return_value=direct), \
             patch.object(server, 'fetch_json') as fetch:
            self.assertIs(server.fetch_research_hourly_history('1h', '3mo'), direct)
            fetch.assert_not_called()
        archive = [dict(row) for row in direct]
        with patch.object(server, 'fetch_technical_history', return_value=direct[-168:]), \
             patch.object(server.strategy_lab_background, 'verified_hourly_research_archive', return_value=archive), \
             patch.object(server, 'fetch_json') as fetch:
            self.assertIs(server.fetch_research_hourly_history('1h', '3mo'), archive)
            fetch.assert_not_called()



    def test_durable_biquote_archive_is_research_only_and_must_be_current(self):
        import time
        from unittest.mock import patch
        import server
        end = int(time.time() // 3600) * 3600 * 1000
        def rows(count, shift=0):
            return [dict(openTime=end-(count-i+shift)*3600000,
                         open=2000., high=2001., low=1999., close=2000.,
                         isOpen=False, providerIsOpen=False, instrument='XAU/USD',
                         source='biquote · XAU/USD Broker/MT5') for i in range(count)]
        direct = rows(168)
        for candidate, usable in ((rows(600), True), (rows(600, 5), False),
                                  (rows(300), False)):
            with (
                self.subTest(usable=usable, count=len(candidate)),
                patch.object(server, 'fetch_technical_history', return_value=direct),
                patch.object(server.strategy_lab_background, 'verified_hourly_research_archive', return_value=None),
                patch.object(server.candle_reliability, 'request', return_value={'rows': candidate}) as read,
                patch('market_review.frame_health', return_value={'state': 'ok'}),
                patch.object(server, 'fetch_json', return_value={}) as external,
                patch.object(server, 'retain_technical_history') as retain,
            ):
                selected = server.fetch_research_hourly_history('1h', '3mo')
                read.assert_called_once_with('read', {'key': 'biquote/1h', 'purpose': 'hourly-research'})
                retain.assert_not_called()
                if usable:
                    self.assertEqual(selected, candidate)
                    external.assert_not_called()
                else:
                    self.assertIs(selected, direct)
                    external.assert_called_once()

if __name__ == "__main__":
    unittest.main()
