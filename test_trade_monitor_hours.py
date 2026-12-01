import unittest
from datetime import datetime
from zoneinfo import ZoneInfo
from unittest.mock import patch

from background_push import trade_monitor_open


class TradeMonitorHours(unittest.TestCase):
    @patch.dict("os.environ", {"BOB_CONFIRMED_MARKET_CLOSURES": ""})
    def test_boundaries_and_holidays(self):
        for local, expected in [
            ("2026-11-30T07:59", False), ("2026-11-30T08:00", True),
            ("2026-11-30T21:59", True), ("2026-11-30T22:00", False),
            ("2026-12-05T12:00", False), ("2026-12-06T12:00", False),
            ("2026-12-24T12:00", False), ("2026-12-31T12:00", False),
            ("2027-03-26T12:00", False), ("2027-03-29T12:00", False),
            ("2027-03-30T08:00", True), ("2027-07-05T08:00", True),
        ]:
            with self.subTest(local=local):
                stamp = datetime.fromisoformat(local).replace(tzinfo=ZoneInfo("Europe/Zurich"))
                self.assertEqual(trade_monitor_open(int(stamp.timestamp() * 1000)), expected)
