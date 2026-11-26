"""Fixed-window aggregation of stored, previously evaluated decision evidence."""
import json
import os
import unittest
import uuid
from datetime import datetime, timezone

import storage_decision_learning as daily
import storage_decision_weekly as weekly


class WeeklyDecisionTests(unittest.TestCase):
    def setUp(self):
        self.end = int(datetime(2026,11,25,tzinfo=timezone.utc).timestamp())

    def item(self, slot, price=101, direction="LONG", shadow="SHORT"):
        _, hour, _ = daily._window(slot)
        at = hour.timestamp()*1000 + 1000
        truths = [{"at": at+h*60000, "price": price} for h in daily.HORIZONS]
        return daily.summarize([(hour, at, 100, True, daily.RULE, direction, shadow, *truths)],slot)

    def test_separate_windows_and_missing_days(self):
        old = self.end-10*weekly.DAY
        new = self.end-3*weekly.DAY
        # Both snapshot dates correspond to trading weekdays (two-day lag).
        rows = [(old, self.item(old, price=99)), (new, self.item(new))]
        result = weekly.summarize(rows,self.end)
        safe = weekly.project(result)
        self.assertEqual(safe["status"],"observed")
        self.assertEqual(safe["previous"]["outcome60m"]["activeHitRatePct"],0)
        self.assertEqual(safe["recent"]["outcome60m"]["activeHitRatePct"],100)
        self.assertEqual(safe["recent"]["missingWeekdays"],4)
        self.assertEqual(safe["recent"]["missingHours"],69)
        self.assertFalse(safe["improvementVerified"])
        self.assertFalse(safe["deletionAuthorized"])

    def test_neutral_and_missing_never_enter_hit_rate(self):
        slot = self.end-3*weekly.DAY
        result = weekly.summarize([(slot,self.item(slot,direction="NEUTRAL",shadow="LONG"))],self.end)
        group = weekly.project(result)["recent"]["outcome60m"]
        self.assertIsNone(group["activeHitRatePct"])
        self.assertEqual(group["neutralShadowFavorable"],1)
        self.assertEqual(group["shadowHitRatePct"],100)

    def test_no_evidence_or_invalid_duplicate(self):
        self.assertEqual(weekly.summarize([],self.end)["status"],"not-observed")
        slot = self.end-3*weekly.DAY
        value = self.item(slot)
        with self.assertRaises(ValueError):
            weekly.summarize([(slot,value),(slot,value)],self.end)
        wrong = self.item(slot-weekly.DAY)
        self.assertEqual(weekly.summarize([(slot,wrong)],self.end)["status"],"not-observed")

    def test_projection_recomputes_rates_and_rejects_bad_counts(self):
        slot = self.end-3*weekly.DAY
        result = weekly.summarize([(slot,self.item(slot))],self.end)
        result["deletionAuthorized"] = True
        result["recent"]["horizons"]["60"]["activeHitRatePct"] = 999
        self.assertEqual(weekly.project(result)["recent"]["outcome60m"]["activeHitRatePct"],100)
        self.assertFalse(weekly.project(result)["deletionAuthorized"])
        result["recent"]["horizons"]["60"]["active"]["favorable"] = 2
        self.assertEqual(weekly.project(result)["status"],"not-observed")


@unittest.skipUnless(os.environ.get("BOB_TEST_DATABASE_URL"),"isolated PostgreSQL CI")
class WeeklyPostgresTests(unittest.TestCase):
    def test_read_preserves_outer_timeout_and_source(self):
        import psycopg
        from psycopg import sql
        schema = "weekly_" + uuid.uuid4().hex
        now = datetime(2026,11,25,tzinfo=timezone.utc)
        with psycopg.connect(os.environ["BOB_TEST_DATABASE_URL"],autocommit=True) as conn:
            conn.execute(sql.SQL("CREATE SCHEMA {}").format(sql.Identifier(schema)))
            try:
                conn.execute(sql.SQL("SET search_path TO {}").format(sql.Identifier(schema)))
                import storage_knowledge
                storage_knowledge.init(conn)
                slot = int(now.timestamp())-3*weekly.DAY
                _, hour, _ = daily._window(slot)
                at = hour.timestamp()*1000+1000
                item = daily.summarize([(hour,at,100,True,daily.RULE,"LONG","SHORT",
                    *[{"at":at+h*60000,"price":101} for h in daily.HORIZONS])],slot)
                conn.execute("INSERT INTO bob_knowledge_snapshots(area,slot,summary) VALUES ('decisions',%s,%s::jsonb)",
                             (slot,json.dumps({"decisionOutcomeSample":item})))
                with conn.transaction():
                    conn.execute("SET LOCAL statement_timeout='10s'")
                    conn.execute("SET LOCAL lock_timeout='3s'")
                    before = conn.execute("SELECT current_setting('statement_timeout'),current_setting('lock_timeout')").fetchone()
                    result = weekly.report(conn,now)
                    after = conn.execute("SELECT current_setting('statement_timeout'),current_setting('lock_timeout')").fetchone()
                    self.assertEqual(before,after)
                    self.assertEqual(weekly.project(result)["recent"]["outcome60m"]["activeHitRatePct"],100)
                    self.assertEqual(conn.execute("SELECT count(*) FROM bob_knowledge_snapshots").fetchone()[0],1)
            finally:
                conn.execute(sql.SQL("DROP SCHEMA {} CASCADE").format(sql.Identifier(schema)))


if __name__ == "__main__":
    unittest.main()
