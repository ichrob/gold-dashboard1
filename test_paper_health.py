"""Regression: all five paper ledgers must advance independently in the background."""
import unittest
from datetime import datetime, timezone
from unittest.mock import Mock
from zoneinfo import ZoneInfo

import paper_health
import paper_portfolios

BASE_COUNT = sum(not p.get("start_at") for p in paper_portfolios.POLICIES.values())

TZ = ZoneInfo("Europe/Zurich")


def millis(day, hour, minute):
    return int(datetime(2026,10,day,hour,minute,tzinfo=TZ).timestamp()*1000)


def connection(checked):
    conn = Mock()
    profiles=list(paper_portfolios.POLICIES) if len(checked)!=BASE_COUNT else [
        p for p,v in paper_portfolios.POLICIES.items() if not v.get("start_at")]
    conn.execute.return_value.fetchall.return_value = [
        (p,{"checkedAt":x} if x is not None else {"status":"scheduled"},None)
        for p,x in zip(profiles,checked)
    ]
    return conn


class PaperHeartbeatTests(unittest.TestCase):
    def test_all_five_recent_are_really_required(self):
        now = millis(12,9,35)
        conn = connection([now-10_000]*BASE_COUNT)
        result = paper_health.snapshot(conn,now)
        self.assertEqual(result["state"],"ok")
        self.assertEqual(result["accountsChecked"],BASE_COUNT)
        self.assertEqual(conn.execute.call_count,1)
        sql,params=conn.execute.call_args.args
        self.assertEqual(len(params),BASE_COUNT)
        self.assertIn("UNION ALL",sql)
        self.assertNotIn("SELECT payload FROM",sql)
        self.assertFalse(result["realOrders"])
        self.assertNotIn("isins",result)

    def test_one_stale_or_missing_account_fails_closed(self):
        now=millis(12,9,35)
        for samples in ([now-1000,now-1000,now-301000,now-1000,now-1000,now-1000,now-1000],
                        [now-1000,None,now-1000,now-1000,now-1000,now-1000,now-1000]):
            with self.subTest(samples=samples):
                result=paper_health.snapshot(connection(samples+[now-1000]*(BASE_COUNT-len(samples))),now)
                self.assertEqual(result["state"],"degraded")

    def test_startup_grace_is_limited_to_first_ten_minutes(self):
        self.assertEqual(paper_health.snapshot(connection([None]*BASE_COUNT),millis(12,8,9))["state"],"warming")
        self.assertEqual(paper_health.snapshot(connection([None]*BASE_COUNT),millis(12,8,11))["state"],"degraded")

    def test_no_false_failure_outside_scheduled_trading(self):
        for now in (millis(12,7,30),millis(12,22,20),millis(11,15,0)):
            with self.subTest(now=now):
                r=paper_health.snapshot(connection([None]*BASE_COUNT),now)
                self.assertEqual(r["state"],"paused")
                self.assertIn(r["sessionMode"], ("night","preparation","weekend"))
                self.assertEqual(r["pauseReason"],"outside-user-trading-window-not-broker-market-closed")

    def test_relaunch_becomes_required_only_from_its_real_start(self):
        import paper_portfolios
        before=paper_portfolios.RELAUNCH_START-60000
        active_before=len([p for p,v in paper_portfolios.POLICIES.items()
                           if not v.get('start_at') or before>=v['start_at']])
        self.assertEqual(active_before,BASE_COUNT)
        monday=int(datetime(2026,11,9,9,35,tzinfo=TZ).timestamp()*1000)
        due=len(paper_portfolios.POLICIES)
        healthy=paper_health.snapshot(connection([monday-1000]*due),monday)
        self.assertEqual(healthy['state'],'ok')
        self.assertEqual(healthy['accountsTotal'],due)
        missing=paper_health.snapshot(connection([monday-1000]*(due-1)+[None]),monday)
        self.assertEqual(missing['state'],'degraded')
        self.assertEqual(missing['accountsChecked'],due-1)

    def test_future_timestamp_does_not_count_as_success(self):
        now=millis(12,12,0)
        self.assertEqual(paper_health.snapshot(connection([now+5000]*BASE_COUNT),now)["state"],"degraded")

    def test_missing_control_not_counted(self):
        now=millis(12,9,35)
        conn=connection([now-1000]*BASE_COUNT)
        conn.execute.return_value.fetchall.return_value.pop()
        self.assertEqual(paper_health.snapshot(conn,now)["state"],"degraded")

    def test_duplicate_profile_rejected(self):
        conn=connection([millis(12,9,34)]*BASE_COUNT)
        rows=conn.execute.return_value.fetchall.return_value
        rows.append(rows[0])
        with self.assertRaises(ValueError):
            paper_health.snapshot(conn,millis(12,9,35))


if __name__=="__main__":
    unittest.main()
