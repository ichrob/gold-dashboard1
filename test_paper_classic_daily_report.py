import sqlite3
import tempfile
import unittest
from pathlib import Path

from paper_classic_daily_report import summarize, PROFILES

START=1796634000000

class DailyReportTest(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.path=Path(self.tmp.name)/'diagnostics.sqlite3'
    def init(self, rows):
        with sqlite3.connect(self.path) as db:
            db.execute('CREATE TABLE profile_cycles(observation_slot INTEGER, profile TEXT, observation_at INTEGER, category TEXT, source_verified INTEGER, PRIMARY KEY(observation_slot,profile))')
            db.executemany('INSERT INTO profile_cycles VALUES(?,?,?,?,?)', rows)
    def test_missing_does_not_create_database(self):
        r=summarize(self.path, START, START+120000, START+90000)
        self.assertFalse(r['evidenceAvailable'])
        self.assertEqual(r['expectedCompletedSlots'],3)
        self.assertIsNone(r['profiles'][PROFILES[0]]['storedWindows'])
        self.assertFalse(self.path.exists())
    def test_missing_table_is_unknown(self):
        with sqlite3.connect(self.path) as db:
            db.execute('CREATE TABLE cycles(slot INTEGER)')
        self.assertFalse(summarize(self.path,START,START+120000,START+90000)['evidenceAvailable'])
    def test_counts_only_stored_completed_slots(self):
        s=START//30000; p=PROFILES[0]
        self.init([(s,p,START+1000,'no_signal',1),(s+1,p,START+31000,'entered',0),
                   (s+3,p,START+91000,'product_gap',1),(s-1,p,START-1000,'other',1)])
        old=self.path.read_bytes()
        r=summarize(self.path,START,START+120000,START+95000)
        self.assertEqual(r['expectedCompletedSlots'],3)
        a=r['profiles'][p]
        self.assertEqual((a['storedWindows'],a['unobservedWindows'],a['sourceUnverified']),(2,1,1))
        self.assertEqual(a['categories']['entered'],1)
        self.assertEqual(a['categories']['product_gap'],0)
        self.assertEqual(r['profiles'][PROFILES[1]]['unobservedWindows'],3)
        self.assertEqual(self.path.read_bytes(),old)
    def test_invalid_evidence_rejected(self):
        self.init([(START//30000,PROFILES[0],START+31000,'other',1)])
        with self.assertRaises(ValueError): summarize(self.path,START,START+120000,START+120000)
    def test_invalid_window_rejected(self):
        for args in [(START+1,START+120000,START+120000),(START,START+120000,START-1),(START,START+15*3600000,START)]:
            with self.assertRaises(ValueError): summarize(self.path,*args)

if __name__=='__main__': unittest.main()
