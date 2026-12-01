import time
import unittest
from decimal import Decimal

from aiven_candle_replay import SIZE, latest_window, reference
from candle_reliability import SOURCES


class CandleReplayTests(unittest.TestCase):
    def test_window_stays_within_one_trading_session(self):
        start = int(time.time() // 60 - 2000) * 60000
        minutes = list(range(SIZE + 3)) + list(range(900, 925))
        bars = [dict(openTime=start + n*60000, open=10, high=11, low=9, close=10,
                     instrument="XAU/USD", source=SOURCES["biquote"]) for n in minutes]
        window = latest_window(bars)
        self.assertEqual(window, [dict(b, isOpen=False, providerIsOpen=False) for b in bars[3:603]])
        self.assertFalse(latest_window(bars[350:]))

    def test_exact_reference_includes_partial_windows(self):
        prices = [Decimal(i)/100 for i in range(1, 601)]
        sums = [sum(sum(prices[max(0, i-w+1):i+1]) for i in range(len(prices)))
                for w in (5, 15, 60)]
        self.assertEqual(reference(prices), (600, sum(prices), *sums))
