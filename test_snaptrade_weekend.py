import unittest
from threading import Event
from unittest.mock import Mock, patch

import snaptrade_bridge as bridge


class WeekendPortfolioTests(unittest.TestCase):
    def run_cycle(self, weekend, requested=False):
        request = Event()
        if requested:
            request.set()
        wake = Mock()
        wake.wait.side_effect = KeyboardInterrupt()
        with patch.object(bridge, '_MANUAL_REFRESH', request), patch.object(bridge, '_WAKE', wake), \
                patch('background_push.gold_weekend_seconds_remaining', return_value=weekend), \
                patch('closed_market_policy.closed_seconds', return_value=weekend), \
                patch.object(bridge, 'load_config') as config, patch.object(bridge, 'refresh') as refresh, \
                patch.object(bridge, 'auto_probe_catalog') as catalog, patch.object(bridge, 'auto_probe_account_symbol'):
            with self.assertRaises(KeyboardInterrupt):
                bridge._loop()
        return refresh.call_count, config.call_count, catalog.call_count, wake.wait.call_args.args[0]

    def test_closed_weekend_cold_start(self):
        self.assertEqual(self.run_cycle(7200), (0, 1, 0, 7200))

    def test_manual_check_during_pause(self):
        self.assertEqual(self.run_cycle(7200, True), (1, 0, 0, 7200))

    @patch('background_push.trade_monitor_open', lambda: True)
    def test_normal_session_resumes(self):
        self.assertEqual(self.run_cycle(0), (1, 0, 1, 60))
