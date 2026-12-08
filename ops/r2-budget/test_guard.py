import sqlite3
import tempfile
import time
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

SCHEMA = (Path(__file__).parent / 'schema.sql').read_text()

class TestGuard(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.path = Path(self.tmp.name) / 'budget.db'
        self.now = int(time.time() * 1000)
        self.db = sqlite3.connect(self.path, isolation_level=None)
        self.db.executescript(SCHEMA)
        self.db.execute('INSERT INTO bob_r2_budget_state_v1 VALUES (1,?,?,?,?,?,?,?,?,0,0,0)',
            (self.now-1000000,self.now+1000000,self.now,1,1,8999999900,899999,8999999))
    def tearDown(self):
        self.db.close()
        self.tmp.cleanup()
    def reserve(self, ident, b=1, a=1, r=1, when=None):
        with sqlite3.connect(self.path,timeout=5,isolation_level=None) as db:
            try:
                db.execute('INSERT INTO bob_r2_budget_reservations_v1 VALUES (?,?,?,?,?)',
                    (ident,self.now if when is None else when,b,a,r))
                return True
            except sqlite3.IntegrityError:
                return False
    def counters(self):
        return self.db.execute('SELECT reserved_bytes,reserved_a,reserved_b FROM bob_r2_budget_state_v1').fetchone()
    def test_parallel(self):
        with ThreadPoolExecutor(max_workers=8) as pool:
            results = list(pool.map(self.reserve,[f'r{i}' for i in range(16)]))
        self.assertEqual(sum(results),1)
        self.assertEqual(self.counters(),(1,1,1))
    def test_duplicate(self):
        self.db.execute('UPDATE bob_r2_budget_state_v1 SET class_a_upper=0,class_b_upper=0')
        self.assertTrue(self.reserve('same'))
        self.assertFalse(self.reserve('same'))
        self.assertEqual(self.counters(),(1,1,1))
    def test_caps(self):
        self.assertFalse(self.reserve('oversize',101))
        self.assertFalse(self.reserve('too-many-a',1,2,1))
        self.assertFalse(self.reserve('too-many-b',1,1,2))
        self.assertEqual(self.counters(),(0,0,0))
        self.assertTrue(self.reserve('exact',100))
        self.assertEqual(self.counters(),(100,1,1))
    def test_missing(self):
        self.db.execute('DELETE FROM bob_r2_budget_state_v1')
        self.assertFalse(self.reserve('missing'))
    def test_stale(self):
        self.db.execute('UPDATE bob_r2_budget_state_v1 SET observed_ms=?',(self.now-300001,))
        self.assertFalse(self.reserve('stale'))
    def test_clock(self):
        self.assertFalse(self.reserve('future',when=self.now+20000))
        self.assertFalse(self.reserve('past',when=self.now-20000))
        self.assertTrue(self.reserve('within_skew',when=self.now-1000))
    def test_expired(self):
        self.db.execute('UPDATE bob_r2_budget_state_v1 SET observed_ms=?,period_end_ms=?',(self.now-2,self.now-1))
        self.assertFalse(self.reserve('expired'))
    def test_expired_db_clock_even_with_old_client(self):
        self.db.execute('UPDATE bob_r2_budget_state_v1 SET observed_ms=?,period_end_ms=?',
                        (self.now-5000,self.now-1000))
        self.assertFalse(self.reserve('old-client',when=self.now-2000))
        self.assertEqual(self.counters(),(0,0,0))
    def test_stale_db_clock_even_with_old_client(self):
        self.db.execute('UPDATE bob_r2_budget_state_v1 SET observed_ms=?',(self.now-301000,))
        self.assertFalse(self.reserve('old-client',when=self.now-2000))
        self.assertEqual(self.counters(),(0,0,0))
    def level(self):
        return self.db.execute('SELECT level FROM bob_r2_budget_status_v1').fetchone()[0]
    def test_warning_and_stop_each_dimension(self):
        for cl, warn, stop in [('peak_bytes_upper',7000000000,9000000000),
                               ('class_a_upper',700000,900000),('class_b_upper',7000000,9000000)]:
            self.db.execute('UPDATE bob_r2_budget_state_v1 SET peak_bytes_upper=0,class_a_upper=0,class_b_upper=0')
            self.db.execute(f'UPDATE bob_r2_budget_state_v1 SET {cl}=?',(warn-1,))
            self.assertEqual(self.level(),'normal')
            self.db.execute(f'UPDATE bob_r2_budget_state_v1 SET {cl}=?',(warn,))
            self.assertEqual(self.level(),'warning')
            self.db.execute(f'UPDATE bob_r2_budget_state_v1 SET {cl}=?',(stop,))
            self.assertEqual(self.level(),'stop')
            self.assertFalse(self.reserve(cl,b=0,a=0,r=1))
        self.assertEqual(self.counters(),(0,0,0))
    def test_warning_includes_reservations(self):
        self.db.execute('UPDATE bob_r2_budget_state_v1 SET peak_bytes_upper=6999999999,class_a_upper=0,class_b_upper=0')
        self.assertEqual(self.level(),'normal')
        self.assertTrue(self.reserve('warning-crossing'))
        self.assertEqual(self.level(),'warning')
    def test_unverified(self):
        self.db.execute('UPDATE bob_r2_budget_state_v1 SET coverage_verified=0')
        self.assertFalse(self.reserve('uncovered'))
        self.db.execute('UPDATE bob_r2_budget_state_v1 SET coverage_verified=1,standard_only=0')
        self.assertFalse(self.reserve('ia'))
    def test_invalid(self):
        self.assertFalse(self.reserve('negative',-1))
        self.assertFalse(self.reserve('no-write',1,0,1))
        self.assertFalse(self.reserve('no-ops',0,0,0))
        self.assertEqual(self.counters(),(0,0,0))

if __name__ == '__main__': unittest.main()
