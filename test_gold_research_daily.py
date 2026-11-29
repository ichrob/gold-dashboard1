import unittest
from contextlib import contextmanager
from datetime import datetime, timezone
from types import SimpleNamespace
from unittest.mock import patch
import gold_research_daily as daily


class DailyTest(unittest.TestCase):
    def setUp(self):
        self.now=datetime(2026,11,25,19,30,tzinfo=timezone.utc)

    def test_external_executor_never_ticks_local_work_or_probe(self):
        with patch.dict("os.environ", {"BOB_INTRADAY_RESEARCH_EXECUTOR": "external",
                                       daily.FLAG: "1", daily.PROBE_FLAG: "1"}), patch.object(
                daily, "run_once") as run, patch.object(daily.preflight, "probe") as probe:
            daily.tick(None, now=self.now)
            run.assert_not_called()
            probe.assert_not_called()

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
            report=daily.run_once(db,now=self.now)
            self.assertEqual(report['status'],'stored')
            self.assertEqual(report['archiveRows'],0)
            self.assertEqual(report['reportStatus'],'insufficient_data')
            self.assertGreaterEqual(report['calculationSeconds'],0)
            self.assertEqual(daily.run_once(db,now=self.now)["status"],"already_stored")
        self.assertEqual(len(saved),1)
        self.assertEqual(saved[0][3],"insufficient_data")
        self.assertTrue(any("ON CONFLICT(run_day,version) DO NOTHING" in s for s in calls))

    def test_failed_stage_rethrows_without_logging_private_error_text(self):
        for stage in ('lookup','archive','calculation','validation','persist'):
            with self.subTest(stage=stage), patch('builtins.print') as log:
                with self.assertRaisesRegex(RuntimeError,'private query details'):
                    with daily.report_stage(stage):
                        raise RuntimeError('private query details')
                log.assert_called_once_with(
                    'BOB_INTRADAY_RESEARCH_STAGE stage='+stage+' error=RuntimeError',
                    flush=True)

    def test_diagnostic_summary_reads_only_saved_report(self):
        from datetime import date
        report=daily.center.run([])
        report["archiveEvidence"]={"sourceKey":"biquote/1m","ambiguousClocks":3,"secret":"private"}
        report["operatingSample"]={"calculationSeconds":1.25}
        class Conn:
            def execute(self,sql):
                self.sql=sql
                return SimpleNamespace(fetchall=lambda:[(
                    date(2026,11,25),daily.center.VERSION,self_now,"insufficient_data",report)])
        self_now=self.now
        conn=Conn()
        with patch.object(daily,"enabled",return_value=True), patch.object(
                daily.center,"run",side_effect=AssertionError("no calculation")):
            result=daily.diagnostic_summary(conn)
        self.assertIn("LIMIT 1",conn.sql)
        self.assertEqual(result["status"],"observed")
        self.assertEqual(result["reportStatus"],"insufficient_data")
        self.assertEqual(result["evidence"]["bars"],0)
        self.assertEqual(result["requiredBars"],2400)
        self.assertEqual(result["archive"]["ambiguousClocks"],3)
        self.assertEqual(result["operatingSample"]["calculationSeconds"],1.25)
        self.assertNotIn("private",str(result))
        self.assertFalse(result["productNetValidated"])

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
