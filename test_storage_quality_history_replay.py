"""Bounded historical quality-label review with durable checkpoints."""
import json
import os
import unittest
import uuid
from datetime import datetime, timezone
from unittest.mock import patch
import storage_quality_history_replay as h

NOW=datetime(2026,11,25,7,tzinfo=timezone.utc)
BEFORE=int(datetime(2026,11,25,tzinfo=timezone.utc).timestamp()*1000)


def row(bar, stored="matched", individual="matched", checked=None, archived=False):
    return (bar,bar if checked is None else checked,stored,
            {"adx":{"status":individual}},None,archived)


class HistoryFoldTests(unittest.TestCase):
    def test_separate_misclassified_missing_mismatch_and_archived(self):
        rows=[row(1),row(2,individual="unavailable"),row(3,individual="mismatch"),
              row(4,archived=True),row(5,checked=BEFORE)]
        counts,tail,chain=h.fold("dmi:5m",rows,BEFORE,h.MIN_BAR,h.empty(),"0"*64)
        self.assertEqual(tail,5)
        self.assertEqual(counts["sampled"],4)
        self.assertEqual(counts["consistentMatched"],1)
        self.assertEqual(counts["storedMatchedWithMissing"],1)
        self.assertEqual(counts["storedMatchedWithMismatch"],1)
        self.assertEqual(counts["archivedOrUnknown"],1)
        self.assertEqual(counts["lateExcluded"],1)
        self.assertTrue(h.valid_counts(counts))
        more,tail2,chain2=h.fold("dmi:5m",[row(6)],BEFORE,tail,counts,chain)
        self.assertEqual(more["sampled"],5)
        self.assertEqual(tail2,6)
        self.assertNotEqual(chain,chain2)
        self.assertEqual(counts["sampled"],4)

    def test_bounds_and_invalid_state_fail_closed(self):
        for rows in ([row(2),row(1)],[row(BEFORE)],[row(2),row(2)],
                     [row(n) for n in range(1,h.PAGE+2)]):
            with self.assertRaises(ValueError):
                h.fold("dmi:5m",rows,BEFORE,h.MIN_BAR,h.empty(),"0"*64)
        counts=h.empty();counts["sampled"]=1
        with self.assertRaises(ValueError):
            h.fold("dmi:5m",[],BEFORE,h.MIN_BAR,counts,"0"*64)

    def test_projection_never_grants_deletion(self):
        groups={f:{"completedScopes":6,"counts":h.empty()} for f in h.sample.FAMILIES}
        result=h.project({"status":"observed","beforeMs":BEFORE,"families":groups,
                          "deletionAuthorized":True,"fullHistoryVerified":True})
        self.assertTrue(result["retainedWindowTraversed"])
        self.assertFalse(result["deletionAuthorized"])
        self.assertFalse(result["fullHistoryVerified"])
        self.assertFalse(result["independentFormulaReplayVerified"])
        self.assertFalse(result["lateBackfillCoverageVerified"])
        groups["dmi"]["counts"]["sampled"]=1
        self.assertEqual(h.project({"status":"observed","beforeMs":BEFORE,"families":groups}),
                         {"status":"not-observed"})

    def test_weekday_and_sunday_evening_deferred_before_resource_access(self):
        for clock in (NOW, datetime(2026,11,25,22,tzinfo=timezone.utc),
                      datetime(2026,11,27,22,59,tzinfo=timezone.utc),
                      datetime(2026,11,29,19,tzinfo=timezone.utc),
                      datetime(2026,11,29,23,tzinfo=timezone.utc)):
            with patch("archive_worker.status") as archive, patch("render_memory_guard.report") as memory:
                self.assertEqual(h.maybe_capture(None,clock)["status"],"weekend-window-deferred")
                archive.assert_not_called()
                memory.assert_not_called()

    def test_weekend_still_requires_archive_and_memory_gates(self):
        for clock in (datetime(2026,11,27,23,tzinfo=timezone.utc),
                      datetime(2026,11,29,18,59,tzinfo=timezone.utc)):
            with patch("archive_worker.status",return_value={"status":"running"}):
                self.assertEqual(h.maybe_capture(None,clock)["status"],"archive-running")
            with patch("archive_worker.status",return_value={"status":"idle"}), patch("render_memory_guard.report",return_value={"status":"memory-pressure"}):
                self.assertEqual(h.maybe_capture(None,clock)["status"],"memory-headroom-unavailable")
            with patch("archive_worker.status",return_value={"status":"idle"}), patch("render_memory_guard.report",return_value={"status":"memory-headroom-observed"}), patch.object(h,"capture",return_value={"status":"page-recorded"}) as capture:
                self.assertEqual(h.maybe_capture(None,clock)["status"],"page-recorded")
                capture.assert_called_once_with(None,clock)


@unittest.skipUnless(os.environ.get("BOB_TEST_DATABASE_URL"),"isolated PostgreSQL CI")
class StagedHistoryPostgresTests(unittest.TestCase):
    def test_pages_resume_fixed_cutoff_and_preserve_source(self):
        import psycopg
        from psycopg import sql
        schema="quality_hist_"+uuid.uuid4().hex
        with psycopg.connect(os.environ["BOB_TEST_DATABASE_URL"],autocommit=True) as conn:
            conn.execute(sql.SQL("CREATE SCHEMA {}").format(sql.Identifier(schema)))
            try:
                conn.execute(sql.SQL("SET search_path TO {}").format(sql.Identifier(schema)))
                conn.execute("""CREATE TABLE bob_metric_checks (
                    version TEXT, scope TEXT, bar_at BIGINT, checked_at BIGINT,
                    payload JSONB NOT NULL, PRIMARY KEY(version,scope,bar_at))""")
                payload={"status":"matched","metrics":{"adx":{"status":"unavailable"}}}
                scope="dmi:5m"
                for i in range(h.PAGE+1):
                    conn.execute("INSERT INTO bob_metric_checks VALUES(%s,%s,%s,%s,%s::jsonb)",
                                 (h.VERSION,scope,i+1,i+1,json.dumps(payload)))
                h.init(conn)
                for _ in range(2*len(h.sample.SCOPES)+2):
                    h.capture(conn,NOW)
                    progress=h.report(conn)
                    if progress.get("retainedWindowTraversed"):
                        break
                self.assertTrue(progress["retainedWindowTraversed"])
                self.assertEqual(progress["beforeMs"],BEFORE)
                self.assertEqual(progress["families"]["dmi"]["counts"]["sampled"],h.PAGE+1)
                self.assertEqual(progress["families"]["dmi"]["counts"]["storedMatchedWithMissing"],h.PAGE+1)
                self.assertFalse(progress["fullHistoryVerified"])
                self.assertEqual(conn.execute("SELECT count(*) FROM bob_metric_checks").fetchone()[0],h.PAGE+1)
                self.assertEqual(conn.execute("SELECT payload FROM bob_metric_checks LIMIT 1").fetchone()[0],payload)
                self.assertEqual(h.capture(conn,NOW)["status"],"retained-window-traversed")
                with conn.transaction():
                    with self.assertRaises(ValueError):
                        h.capture(conn,NOW)
            finally:
                conn.execute(sql.SQL("DROP SCHEMA {} CASCADE").format(sql.Identifier(schema)))


if __name__=="__main__":
    unittest.main()
