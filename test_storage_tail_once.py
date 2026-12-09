"""One-shot tail reclamation never repeats, rewrites evidence or leaks secrets."""
import json
import os
import unittest
from datetime import datetime, timezone
from unittest.mock import Mock, patch

import storage_tail_once as tail
import storage_maintenance as maintenance

SUNDAY = datetime(2026, 11, 1, 9, tzinfo=timezone.utc).timestamp()
MONDAY = datetime(2026, 11, 2, 9, tzinfo=timezone.utc).timestamp()
CONFIG = {"id": "sunday-reclaim-test", "table": "bob_diagnostic_history",
          "confirmed": True}


class FakeConnection:
    autocommit = True

    def __init__(self):
        self.ids = set()
        self.calls = []
        self.next_claim = False

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False

    def transaction(self):
        return self

    def execute(self, sql, params=None):
        self.calls.append((sql, params))
        if 'ON CONFLICT(id) DO NOTHING RETURNING id' in sql:
            requested = params[0]
            self.next_claim = requested not in self.ids
            self.ids.add(requested)
        return self

    def fetchone(self):
        return ("claimed",) if self.next_claim else None


class TailSafetyTests(unittest.TestCase):
    def env(self, config=CONFIG):
        return patch.dict(os.environ, {
            "BOB_STORAGE_TAIL_RECLAIM_ONCE": json.dumps(config),
        })

    def test_no_config_or_malformed_config_never_connects(self):
        with patch.dict(os.environ, {"BOB_STORAGE_TAIL_RECLAIM_ONCE": ""}):
            factory = Mock()
            self.assertEqual(tail.run_once(factory=factory)["status"], "disabled")
            factory.assert_not_called()
        for config in ({**CONFIG, "table": "bob_decision_audit"},
                       {**CONFIG, "confirmed": 1},
                       {**CONFIG, "password": "secret"},
                       {**CONFIG, "id": "../unsafe"},
                       {**CONFIG, "confirmed": False}):
            with self.subTest(config=config), self.env(config):
                self.assertIsNone(tail.configuration())

    def test_android_image_tail_is_allowed_but_single_claim_only(self):
        cfg = {"id": "image-prune-vacuum-test",
               "table": "bob_android_list_images", "confirmed": True}
        self.assertIn("bob_android_list_images", maintenance._TABLES)
        answer = {"status": "checked", "tables": [{
            "table": "bob_android_list_images",
            "status": "command-completed",
            "observedRelationBytesDecrease": 65536}]}
        conn = FakeConnection()
        vacuum = Mock(return_value=answer)
        with self.env(cfg), patch.object(tail, "_preflight",
             return_value="approved-for-one-table-vacuum"):
            self.assertEqual(tail.configuration()["table"], "bob_android_list_images")
            first = tail.run_once(factory=lambda:conn,vacuum=vacuum,now=SUNDAY)
            second = tail.run_once(factory=lambda:conn,vacuum=vacuum,now=SUNDAY)
        self.assertEqual(first["status"], "completed")
        self.assertEqual(first["observedRelationBytesDecrease"], 65536)
        self.assertIsNone(first["diskBytesFreed"])
        self.assertFalse(first["evidenceDeleted"])
        self.assertEqual(second["status"], "already-claimed")
        vacuum.assert_called_once()
        self.assertTrue(vacuum.call_args.kwargs["reclaim_image_tail"])
        self.assertEqual(vacuum.call_args.kwargs["target_table"],
                         "bob_android_list_images")

    def test_readonly_claim_receipt_distinguishes_completed_from_claimed(self):
        class Reader:
            def __init__(self, record, exists=True):
                self.record, self.exists, self.calls = record, exists, []
                self.last = ""
                self.timeout = "3s"
            def transaction(self):
                return self
            def __enter__(self):
                return self
            def __exit__(self, *args):
                return False
            def execute(self, sql, params=None):
                self.calls.append((sql, params))
                self.last = sql
                return self
            def fetchone(self):
                if self.last == "SHOW statement_timeout":
                    return (self.timeout,)
                if "to_regclass(" in self.last:
                    return ("bob_storage_tail_reclaim_attempts",) if self.exists else (None,)
                return self.record
        with self.env():
            reader = Reader(("bob_diagnostic_history", "completed", 0,
                             datetime(2026, 11, 14, 1, tzinfo=timezone.utc)))
            result = tail.receipt_status(reader)
            self.assertEqual(result["status"], "observed")
            self.assertEqual(result["attemptStatus"], "completed")
            self.assertEqual(result["observedRelationBytesDecrease"], 0)
            self.assertIsNone(result["diskBytesFreed"])
            self.assertEqual(len(reader.calls), 5)
            self.assertEqual(reader.calls[-2][1], (CONFIG["id"],))
            self.assertEqual(reader.calls[-1][1], ("3s",))
            self.assertIn("set_config('statement_timeout'", reader.calls[-1][0])
            self.assertNotIn(CONFIG["id"], json.dumps(result))
            self.assertFalse(any("VACUUM" in sql or "CREATE " in sql
                                 for sql, _ in reader.calls))
            unknown = tail.receipt_status(Reader(None))
            self.assertEqual(unknown["status"], "not-observed")
            self.assertIsNone(unknown["attemptStatus"])
            missing = tail.receipt_status(Reader(None, exists=False))
            self.assertEqual(missing["status"], "not-observed")
            mismatch = tail.receipt_status(Reader(
                ("bob_metric_checks", "completed", 500, "private-clock")))
            self.assertEqual(mismatch["status"], "claim-mismatch")
            self.assertNotIn("private-clock", json.dumps(mismatch))
            deferred = tail.receipt_status(Reader(
                ("bob_diagnostic_history", "deferred", 1234,
                 datetime(2026, 11, 14, 1, tzinfo=timezone.utc))))
            self.assertEqual(deferred["attemptStatus"], "deferred")
            self.assertIsNone(deferred["observedRelationBytesDecrease"])
            failed = Reader(None)
            failed.execute = lambda *_args: (_ for _ in ()).throw(
                RuntimeError("PRIVATE-CREDENTIAL"))
            error = tail.receipt_status(failed)
            self.assertEqual(error["status"], "unavailable")
            self.assertNotIn("PRIVATE", json.dumps(error))
        with patch.dict(os.environ, {"BOB_STORAGE_TAIL_RECLAIM_ONCE": ""}):
            self.assertEqual(tail.receipt_status(Reader(None))["status"],
                             "disabled")

    def test_market_hours_fail_before_connection(self):
        with self.env():
            factory = Mock()
            result = tail.run_once(factory=factory, now=MONDAY)
        self.assertEqual(result["status"], "market-hours-deferred")
        factory.assert_not_called()

    def test_stale_proof_never_claims(self):
        conn = FakeConnection()
        with self.env(), patch.object(tail, "_preflight",
                                      return_value="backup-proof-not-fresh"):
            result = tail.run_once(factory=lambda: conn, vacuum=Mock(), now=SUNDAY)
        self.assertEqual(result["status"], "backup-proof-not-fresh")
        self.assertEqual(conn.calls, [])

    def test_once_only_claim_and_single_fixed_target(self):
        conn = FakeConnection()
        result = {"status": "checked", "tables": [{
            "table": "bob_diagnostic_history", "status": "command-completed",
            "observedRelationBytesDecrease": 32768,
        }]}
        vacuum = Mock(return_value=result)
        with self.env(), patch.object(tail, "_preflight",
                                      return_value="approved-for-one-table-vacuum"):
            first = tail.run_once(factory=lambda: conn, vacuum=vacuum, now=SUNDAY)
            second = tail.run_once(factory=lambda: conn, vacuum=vacuum, now=SUNDAY)
        self.assertEqual(first["status"], "completed")
        self.assertEqual(first["observedRelationBytesDecrease"], 32768)
        self.assertIsNone(first["diskBytesFreed"])
        self.assertEqual(second["status"], "already-claimed")
        vacuum.assert_called_once()
        self.assertEqual(vacuum.call_args.kwargs["target_table"], "bob_diagnostic_history")
        self.assertTrue(vacuum.call_args.kwargs["reclaim_analysis_tail"])
        self.assertFalse(first["evidenceDeleted"])

    def test_busy_vacuum_is_not_success_and_not_retried(self):
        conn = FakeConnection()
        vacuum = Mock(return_value={"status": "busy", "tables": []})
        with self.env(), patch.object(tail, "_preflight",
                                      return_value="approved-for-one-table-vacuum"):
            first = tail.run_once(factory=lambda:conn,vacuum=vacuum,now=SUNDAY)
            second = tail.run_once(factory=lambda:conn,vacuum=vacuum,now=SUNDAY)
        self.assertEqual(first["status"], "deferred-busy")
        self.assertEqual(second["status"], "already-claimed")
        vacuum.assert_called_once()

    def test_no_spoofed_completion_or_secret_output(self):
        for answer in ({"status":"checked", "tables":[]},
                       {"status":"checked","tables":[{
                           "table":"bob_diagnostic_history",
                           "status":"command-completed",
                           "observedRelationBytesDecrease":True}]},
                       {"status":"checked","tables":[{
                           "table":"bob_decision_audit",
                           "status":"command-completed",
                           "observedRelationBytesDecrease":100}]}):
            conn=FakeConnection()
            with self.subTest(answer=answer), self.env(), patch.object(
                tail,"_preflight",return_value="approved-for-one-table-vacuum"):
                result=tail.run_once(factory=lambda:conn,vacuum=lambda **kw:answer,now=SUNDAY)
            self.assertEqual(result["status"], "deferred")
            self.assertNotIn("fileId",json.dumps(result))
        conn=FakeConnection()
        with self.env(), patch.object(tail,"_preflight",
            return_value="approved-for-one-table-vacuum"):
            result=tail.run_once(factory=lambda:conn,
                vacuum=Mock(side_effect=RuntimeError("secret-password")),now=SUNDAY)
        self.assertEqual(result["status"],"failed")
        self.assertEqual(result["errorType"],"RuntimeError")
        self.assertNotIn("secret-password",json.dumps(result))

    def test_reject_arbitrary_sql_identifiers_before_opening_connection(self):
        factory=Mock()
        with self.assertRaises(ValueError):
            maintenance.run_once(factory=factory,target_table="bob_decision_audit")
        factory.assert_not_called()

    def test_volume_and_restore_proof_gate(self):
        conn=FakeConnection()
        verified={"latestVerifiedAttempt":{
            "status":"verified","restoreVerified":True,
            "remoteDownloadVerified":True,"evidenceDeleted":False,
            "updatedAt":datetime.fromtimestamp(SUNDAY-1800,timezone.utc).isoformat()}}
        volume={"status":"observed", "resource":tail._RESOURCE,
                "observedAt":SUNDAY-60, "diskUsage":660_000_000,"unit":"bytes"}
        with patch("archive_worker.status",return_value={"status":"ready"}), \
             patch("storage_budget.archive_status",return_value=verified), \
             patch("render_disk_metrics.report",return_value=volume), \
             patch("render_memory_guard.report", return_value={
                 "status":"memory-headroom-observed"}) as ram:
            self.assertEqual(tail._preflight(conn,SUNDAY),
                             "approved-for-one-table-vacuum")
            ram.assert_called_once()
        for ram_result, state in (({"status":"memory-pressure"}, "memory-pressure"),
                                  ({"status":"memory-proof-unavailable"}, "memory-proof-unavailable"),
                                  ({}, "memory-proof-unavailable")):
            conn=FakeConnection()
            vacuum=Mock()
            with self.subTest(memory=state), self.env(), \
                 patch("archive_worker.status",return_value={"status":"ready"}), \
                 patch("storage_budget.archive_status",return_value=verified), \
                 patch("render_disk_metrics.report",return_value=volume), \
                 patch("render_memory_guard.report",return_value=ram_result):
                result=tail.run_once(factory=lambda:conn, vacuum=vacuum, now=SUNDAY)
            self.assertEqual(result["status"],state)
            self.assertIsNone(result["diskBytesFreed"])
            self.assertEqual(conn.calls,[])
            self.assertEqual(conn.ids,set())
            vacuum.assert_not_called()
        for bad in ({**volume,"diskUsage":4_500_000_000},
                    {**volume,"observedAt":SUNDAY-400},
                    {**volume,"resource":"another-volume"}):
            with self.subTest(volume=bad), \
                 patch("archive_worker.status",return_value={"status":"ready"}), \
                 patch("storage_budget.archive_status",return_value=verified), \
                 patch("render_disk_metrics.report",return_value=bad), \
                 patch("render_memory_guard.report") as ram:
                self.assertEqual(tail._preflight(conn,SUNDAY),
                                 "fresh-volume-proof-unavailable")
                ram.assert_not_called()
        with patch("archive_worker.status",return_value={"status":"running"}):
            self.assertEqual(tail._preflight(conn,SUNDAY),"archive-running")


@unittest.skipUnless(os.environ.get("BOB_TEST_DATABASE_URL"),
                     "PostgreSQL CI database required")
class DurableClaimTests(unittest.TestCase):
    def test_locked_relation_defers_real_vacuum_and_consumes_claim_once(self):
        import psycopg
        import uuid
        dsn=os.environ["BOB_TEST_DATABASE_URL"]
        schema="tail_lock_"+uuid.uuid4().hex
        target=schema+".bob_metric_checks"

        class IsolatedConnection:
            autocommit=True

            def __enter__(self):
                self.conn=psycopg.connect(dsn,autocommit=True,
                    options="-c lock_timeout=1000 -c search_path="+schema)
                return self

            def __exit__(self,*args):
                self.conn.close()

            def transaction(self):
                return self.conn.transaction()

            def execute(self,statement,params=None):
                # Only map the fixed production relation to this test's
                # isolated table. Locking, VACUUM and durable SQL stay real.
                mapped=tuple(target if p=="public.bob_metric_checks" else p
                             for p in params) if params else params
                return self.conn.execute(statement.replace(
                    "public.bob_metric_checks",target),mapped)

        config={"id":"locked-tail-test","table":"bob_metric_checks",
                "confirmed":True}
        with psycopg.connect(dsn,autocommit=True) as admin:
            admin.execute("CREATE SCHEMA "+schema)
            try:
                admin.execute("CREATE TABLE "+target+" (id int, payload text)")
                admin.execute("INSERT INTO "+target+" VALUES (1,'original')")
                vacuum=Mock(wraps=maintenance.run_once)
                with admin.transaction(), patch.dict(os.environ,{
                        "BOB_STORAGE_TAIL_RECLAIM_ONCE":json.dumps(config)}), \
                     patch.object(tail,"_preflight",
                         return_value="approved-for-one-table-vacuum"):
                    # Conflicts with VACUUM while allowing the relation-size
                    # read. SKIP_LOCKED used to report a false completion.
                    admin.execute("LOCK TABLE "+target+
                                  " IN SHARE UPDATE EXCLUSIVE MODE")
                    first=tail.run_once(factory=IsolatedConnection,
                                        vacuum=vacuum,now=SUNDAY)
                    second=tail.run_once(factory=IsolatedConnection,
                                         vacuum=vacuum,now=SUNDAY)
                self.assertEqual(first["status"],"deferred")
                self.assertIsNone(first["diskBytesFreed"])
                self.assertEqual(second["status"],"already-claimed")
                vacuum.assert_called_once()
                self.assertEqual(admin.execute("SELECT * FROM "+target).fetchall(),
                                 [(1,"original")])
                self.assertEqual(admin.execute("SELECT status,relation_bytes_reduced FROM "+
                    schema+".bob_storage_tail_reclaim_attempts").fetchall(),[("deferred",0)])
            finally:
                admin.execute("DROP SCHEMA "+schema+" CASCADE")

    def test_one_claim_survives_new_connections(self):
        import psycopg
        import uuid
        dsn=os.environ["BOB_TEST_DATABASE_URL"]
        schema="tail_claim_"+uuid.uuid4().hex
        with psycopg.connect(dsn,autocommit=True) as admin:
            admin.execute("CREATE SCHEMA "+schema)
            try:
                def factory():
                    return psycopg.connect(dsn,autocommit=True,
                        options="-c search_path="+schema)
                answer={"status":"checked","tables":[{
                    "table":"bob_diagnostic_history","status":"command-completed",
                    "observedRelationBytesDecrease":0}]}
                vacuum=Mock(return_value=answer)
                with patch.dict(os.environ,{
                    "BOB_STORAGE_TAIL_RECLAIM_ONCE":json.dumps(CONFIG)}), \
                     patch.object(tail,"_preflight",
                         return_value="approved-for-one-table-vacuum"):
                    first=tail.run_once(factory=factory,vacuum=vacuum,now=SUNDAY)
                    second=tail.run_once(factory=factory,vacuum=vacuum,now=SUNDAY)
                self.assertEqual(first["status"],"completed")
                self.assertEqual(second["status"],"already-claimed")
                self.assertEqual(vacuum.call_count,1)
                with factory() as conn:
                    row=conn.execute("SELECT status,relation_bytes_reduced "
                        "FROM bob_storage_tail_reclaim_attempts").fetchone()
                    self.assertEqual(row,("completed",0))
            finally:
                admin.execute("DROP SCHEMA "+schema+" CASCADE")


if __name__ == "__main__":
    unittest.main()
