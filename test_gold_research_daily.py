import unittest
from contextlib import contextmanager
from datetime import datetime, timezone
from types import SimpleNamespace
from unittest.mock import patch
import gold_research_daily as daily


class DailyTest(unittest.TestCase):
    def setUp(self):
        self.now=datetime(2026,11,25,19,30,tzinfo=timezone.utc)

    def test_disabled_no_db(self):
        with patch.object(daily,"enabled",return_value=False):
            self.assertEqual(daily.run_once(None,now=self.now)["status"],"disabled")

    def test_outside_window_no_db(self):
        with patch.object(daily,"enabled",return_value=True):
            self.assertEqual(daily.run_once(None,now=self.now.replace(hour=18))["status"],
                             "outside_window")
            self.assertEqual(daily.run_once(None,now=self.now.replace(day=28))["status"],
                             "outside_window")

    def test_insert_and_dedup(self):
        saved=[]
        active=[]
        calls=[]
        class Conn:
            def execute(self,sql,params=None):
                calls.append(sql)
                if sql.startswith("SELECT 1"):
                    row=(1,) if saved else None
                elif sql.startswith("INSERT INTO"):
                    saved.append(params)
                    row=(params[0],)
                else:
                    row=None
                return SimpleNamespace(fetchone=lambda:row)
        @contextmanager
        def db():
            active.append(True)
            try:
                yield Conn()
            finally:
                active.pop()
        original=daily.center.run
        def calculate(raw):
            self.assertFalse(active)
            return original(raw)
        with patch.object(daily,"enabled",return_value=True), patch.object(
                daily.preflight,"headroom",return_value={"allowed":True}), patch.object(
                daily.archive,"read_rows",return_value=([],{"ambiguousClocks":0})), patch.object(
                daily.center,"run",side_effect=calculate):
            self.assertEqual(daily.run_once(db,now=self.now)["status"],"stored")
            self.assertEqual(daily.run_once(db,now=self.now)["status"],"already_stored")
        self.assertEqual(len(saved),1)
        self.assertEqual(saved[0][3],"insufficient_data")
        self.assertTrue(any("ON CONFLICT(run_day,version) DO NOTHING" in s for s in calls))

    def test_memory_guard_before_db(self):
        with patch.object(daily,"enabled",return_value=True), patch.object(
                daily.preflight,"headroom",return_value={"allowed":False}):
            self.assertEqual(daily.run_once(None,now=self.now)["status"],"deferred_memory")

    def test_report_rejects_live_and_large_payload(self):
        report=daily.center.run([])
        for key in ("automaticOrder","productNetValidated","liveRuleChanged"):
            with self.assertRaises(ValueError):
                daily.validate_report(dict(report,**{key:True}))
        with self.assertRaises(ValueError):
            daily.validate_report(dict(report,large="x"*65537))


if __name__=="__main__":
    unittest.main()
