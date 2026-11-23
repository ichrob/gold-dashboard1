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


if __name__ == "__main__":
    unittest.main()
