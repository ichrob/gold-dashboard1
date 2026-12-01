import json
import random
import unittest
from datetime import datetime, timedelta, timezone

import idle_work_schedule as schedule
import stop_target_audit as audit


class IncrementalResults(unittest.TestCase):
    def test_checkpoint_restarts_match_full_path_at_every_observation(self):
        start = datetime(2026, 12, 1, tzinfo=timezone.utc)
        end = start + timedelta(minutes=8)
        for seed in range(40):
            rng = random.Random(seed)
            sign = (-1, 1)[seed % 2]
            plan = dict(kind="candidate", direction="LONG" if sign==1 else "SHORT",
                        unit="USD/oz", entry=100, stop=100-sign*5, target=100+sign*12)
            progress = None
            points = []
            for elapsed in (0, 15, 35, 46, 170, 205, 475, 480):
                now = start + timedelta(seconds=elapsed)
                new = [] if elapsed in (35,170,480) else [(now, rng.randint(94,112))]
                points.extend(new)
                result, progress = audit.checkpoint_result(plan,start,end,new,now,True,progress)
                progress = json.loads(json.dumps(progress))
                fixed = audit.evaluate(plan,start,end,points,now)
                variants = {name:audit.evaluate_lifecycle(plan,start,end,points,now,trailing=name=="trailing")
                            for name in ("fixed","trailing")}
                expected = dict(fixed,lifecycleEnabled=True,lifecycle=variants,
                                complete=all(item["complete"] for item in variants.values()))
                self.assertEqual(result, expected, (seed, elapsed))

    def test_weekend_and_dst_research_deadline(self):
        friday = datetime(2026,3,27,20,tzinfo=timezone.utc)
        monday = datetime(2026,3,30,18,tzinfo=timezone.utc)
        self.assertEqual(schedule.next_research_check(friday,0,False),(monday-friday).total_seconds())
        self.assertEqual(schedule.next_research_check(monday,900,False),900)
        self.assertEqual(schedule.next_research_check(monday,0,True),86400)

class PushWakeups(unittest.TestCase):
    def test_empty_queue_sleeps_until_signal_and_restart_loads_due_work(self):
        from unittest.mock import MagicMock, patch
        import push_server
        for due, wait in ((None, None), (1030000, 30), (999000, 15)):
            database = MagicMock()
            database.return_value.__enter__.return_value.execute.return_value.fetchone.return_value = (due,)
            with patch.object(push_server, 'db', database), patch.object(push_server.time, 'time', return_value=1000), \
                 patch.object(push_server.idle_work, 'push_changed') as signal, \
                 patch.object(push_server, 'deliver_background_tests') as deliver:
                signal.wait.side_effect = StopIteration()
                with self.assertRaises(StopIteration):
                    push_server.background_test_loop()
                signal.wait.assert_called_once_with(wait)
                self.assertEqual(deliver.call_count, int(wait == 15))

class DatabaseResume(unittest.TestCase):
    def test_late_quote_replays_and_idle_check_preserves_row(self):
        import os
        from unittest.mock import patch
        dsn = os.environ.get("BOB_TEST_DATABASE_URL")
        if os.environ.get("GITHUB_ACTIONS") != "true" or not dsn:
            self.skipTest("isolated CI database")
        import psycopg
        from psycopg.conninfo import conninfo_to_dict
        info = conninfo_to_dict(dsn)
        self.assertIn(info.get("host"), ("localhost","127.0.0.1","::1"))
        self.assertEqual(info.get("dbname"), "bob_auth_test")
        start = datetime.now(timezone.utc) - timedelta(seconds=40)
        plan = dict(kind="candidate",direction="LONG",entry=100,stop=95,target=110,unit="USD/oz")
        with psycopg.connect(dsn) as conn, patch.object(audit,"_last_check",0), patch.object(audit,"_batch_after",""):
            conn.execute("""CREATE TEMP TABLE bob_stop_target_tests (id text PRIMARY KEY, started_at timestamptz,
                ends_at timestamptz, plan jsonb, result jsonb, checked_at timestamptz, complete bool DEFAULT false)""")
            conn.execute("""CREATE TEMP TABLE bob_spot_observations (stream text, quote_at timestamptz,
                price double precision, PRIMARY KEY(stream,quote_at))""")
            conn.execute("INSERT INTO bob_stop_target_tests(id,started_at,ends_at,plan,result) VALUES ('k',%s,%s,%s,%s)",
                         (start,start+timedelta(hours=4),json.dumps(plan),'{"lifecycleEnabled":true}'))
            def quote(second,price):
                conn.execute("INSERT INTO bob_spot_observations VALUES ('gold-api-xau-usd-v1',%s,%s)",
                             (start+timedelta(seconds=second),price))
            def run():
                audit._last_check=0
                audit.harvest(conn)
                return conn.execute("SELECT result,ctid::text FROM bob_stop_target_tests").fetchone()
            quote(25,102)
            before,tid=run()
            self.assertEqual(before["samples"],1)
            self.assertEqual(run()[1],tid)
            quote(35,104)
            self.assertEqual(run()[0]["samples"],2)
            quote(10,111)
            final,_=run()
            self.assertEqual(final["status"],"observed-target")
            self.assertEqual(final["observedAt"],(start+timedelta(seconds=10)).isoformat())
            self.assertNotIn("_progress",final)
