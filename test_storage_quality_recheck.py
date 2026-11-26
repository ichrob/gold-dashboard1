"""Historical aggregate-label review never changes source evidence."""
import json
import os
import unittest
import uuid
from datetime import datetime, timezone

import storage_quality_recheck as q

SLOT = int(datetime(2026,11,25,tzinfo=timezone.utc).timestamp())
AT = (SLOT-3600)*1000


def row(scope="dmi:5m", stored="matched", statuses=("matched",),
        archived=False, classification=None, checked=AT):
    keys=("adx","plusDI","minusDI")
    metrics={key:{"status":value} for key,value in zip(keys,statuses)}
    return scope,stored,metrics,classification,archived,checked


class HistoricalQualityTests(unittest.TestCase):
    def test_old_matched_missing_and_mismatch_are_separate(self):
        result=q.summarize([row(statuses=("matched","unavailable")),
                            row(statuses=("mismatch","unavailable")),
                            row(),row(stored="unavailable",statuses=()),
                            row(archived=True),row(statuses=("unknown",))],SLOT)
        dmi=result["families"]["dmi"]
        self.assertEqual(dmi["sampled"],6)
        self.assertEqual(dmi["storedMatched"],4)
        self.assertEqual(dmi["storedMatchedWithMissing"],1)
        self.assertEqual(dmi["storedMatchedWithMismatch"],1)
        self.assertEqual(dmi["consistentMatched"],1)
        self.assertEqual(dmi["archivedOrUnknown"],2)
        self.assertFalse(result["independentFormulaReplayVerified"])
        self.assertEqual(q.project(result),result)

    def test_late_capture_excluded_and_version_counted(self):
        result=q.summarize([row(checked=SLOT*1000),
            row(scope="display:15m",classification="metric-status-v2")],SLOT)
        self.assertEqual(result["families"]["dmi"]["sampled"],0)
        self.assertEqual(result["families"]["display"]["newClassification"],1)
        self.assertEqual(q.summarize([],SLOT)["status"],"not-observed")
        with self.assertRaises(ValueError):
            q.summarize([row()]*(q.PER_SCOPE+1),SLOT)

    def test_projection_rejects_inconsistent_counts_and_deletion_claims(self):
        result=q.summarize([row()],SLOT)
        result["deletionAuthorized"]=True
        self.assertFalse(q.project(result)["deletionAuthorized"])
        result["families"]["dmi"]["consistentMatched"]=2
        self.assertEqual(q.project(result)["status"],"not-observed")


@unittest.skipUnless(os.environ.get("BOB_TEST_DATABASE_URL"),"isolated PostgreSQL CI")
class HistoricalQualityPostgresTests(unittest.TestCase):
    def test_read_only_indexed_scope_sample_and_outer_timeout_preserved(self):
        import psycopg
        from psycopg import sql
        schema="quality_recheck_"+uuid.uuid4().hex
        with psycopg.connect(os.environ["BOB_TEST_DATABASE_URL"],autocommit=True) as conn:
            conn.execute(sql.SQL("CREATE SCHEMA {}").format(sql.Identifier(schema)))
            try:
                conn.execute(sql.SQL("SET search_path TO {}").format(sql.Identifier(schema)))
                conn.execute("""CREATE TABLE bob_metric_checks (
                    version TEXT,scope TEXT,bar_at BIGINT,checked_at BIGINT,
                    payload JSONB NOT NULL,PRIMARY KEY(version,scope,bar_at))""")
                payload={"status":"matched","metrics":{"adx":{"status":"unavailable"}}}
                conn.execute("INSERT INTO bob_metric_checks VALUES (%s,%s,%s,%s,%s::jsonb)",
                             (q.VERSION,"dmi:5m",AT,AT,json.dumps(payload)))
                with conn.transaction():
                    conn.execute("SET LOCAL statement_timeout='10s'")
                    conn.execute("SET LOCAL lock_timeout='3s'")
                    before=conn.execute("SELECT current_setting('statement_timeout'),current_setting('lock_timeout')").fetchone()
                    result=q.capture(conn,SLOT)
                    self.assertEqual(result["status"],"observed")
                    self.assertEqual(result["families"]["dmi"]["storedMatchedWithMissing"],1)
                    self.assertEqual(conn.execute("SELECT current_setting('statement_timeout'),current_setting('lock_timeout')").fetchone(),before)
                    self.assertEqual(conn.execute("SELECT payload FROM bob_metric_checks").fetchone()[0],payload)
            finally:
                conn.execute(sql.SQL("DROP SCHEMA {} CASCADE").format(sql.Identifier(schema)))


if __name__=="__main__":
    unittest.main()
