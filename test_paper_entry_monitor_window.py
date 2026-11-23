"""Offline regression for PAPER-only entry cutoff, never broker orders."""
import unittest
from datetime import datetime
from zoneinfo import ZoneInfo

import paper_simulation as paper

CH = ZoneInfo("Europe/Zurich")


def millis(hour, minute, second=0, day=23):
    return int(datetime(2026, 11, day, hour, minute, second, tzinfo=CH).timestamp()*1000)


class PaperEntryMonitorWindowTests(unittest.TestCase):
    def test_new_entry_must_precede_2145_swiss_exit_monitor(self):
        self.assertTrue(paper.paper_entry_window(millis(8,0)))
        self.assertTrue(paper.paper_entry_window(millis(21,44,59)))
        self.assertFalse(paper.paper_entry_window(millis(21,45)))
        self.assertFalse(paper.paper_entry_window(millis(21,59)))
        self.assertFalse(paper.paper_entry_window(millis(22,0)))
        self.assertFalse(paper.paper_entry_window(millis(7,59)))
        self.assertFalse(paper.paper_entry_window(millis(12,0,day=22)))  # Sunday
        for bad in (None, 0, float("nan"), True, "2026-11-23T21:45"):
            self.assertFalse(paper.paper_entry_window(bad))

    def test_case_creation_cannot_backdate_end_before_entry(self):
        market={"plan":{"direction":"LONG","entry":3650.,"stop":3630.,"target":3690.}}
        choice={"isin":"TEST-ONLY"}
        with self.assertRaisesRegex(ValueError,"Monitorfensters"):
            paper.new_case(market,choice,None,millis(21,50),cash=800)

    def test_last_trading_gate_and_time_survive_the_cutoff(self):
        control = {}
        before = millis(21,44,59)
        cutoff = millis(21,45)
        self.assertTrue(paper.remember_last_trading_entry_block(
            control, 'ABWARTEN: kein bestätigter gültiger Goldplan', before))
        self.assertEqual(control['lastTradingEntryBlockCode'], 'no-direction')
        self.assertEqual(control['lastTradingEntryBlockAt'], before)

        # The after-hours gate remains available through the normal journal,
        # but must not replace the final in-window code or original time.
        self.assertFalse(paper.remember_last_trading_entry_block(
            control,
            'Paper-Einstieg ausserhalb des 08:00-21:45 Monitorfensters; '
            'keine Position ohne anschliessenden Ausstiegsmonitor',
            cutoff))
        self.assertEqual(control['lastTradingEntryBlockCode'], 'no-direction')
        self.assertEqual(control['lastTradingEntryBlockAt'], before)

    def test_genuine_entry_clears_the_in_window_gate_but_night_does_not(self):
        control = {
            'lastTradingEntryBlockCode': 'product-quote-missing',
            'lastTradingEntryBlockAt': millis(21,44,58),
        }
        entered_at = millis(21,44,59)
        self.assertTrue(paper.remember_last_trading_entry_block(
            control, 'Neuer Simulationsfall gespeichert', entered_at,
            entered=True))
        self.assertIsNone(control['lastTradingEntryBlockCode'])
        self.assertEqual(control['lastTradingEntryBlockAt'], entered_at)

        self.assertFalse(paper.remember_last_trading_entry_block(
            control, 'DEGIRO-Produkte nachts nicht handelbar', millis(22,0)))
        self.assertIsNone(control['lastTradingEntryBlockCode'])
        self.assertEqual(control['lastTradingEntryBlockAt'], entered_at)


if __name__ == "__main__":
    unittest.main()
