import unittest
from datetime import datetime, timedelta, timezone
from unittest.mock import patch
import gold_research_forward as forward
import gold_research_page as page


class ForwardTest(unittest.TestCase):
    def setUp(self):
        self.now=datetime(2026,11,25,19,30,tzinfo=timezone.utc)
        self.report={"evidence":{"source":"fixture"},"walkForward":{"status":"descriptive_only",
            "folds":[{"selected":"momentum"}]}}

    def test_freeze_no_backfill(self):
        state=forward.advance([],self.report,None,now=self.now)
        self.assertEqual(state["candidate"],"momentum")
        self.assertEqual(state["attempts"],0)
        self.assertEqual(forward.advance([],{},{"forwardReview":state},now=self.now),state)

    def test_unknown_future_session(self):
        state=forward.advance([],self.report,None,now=self.now)
        new=forward.advance([],{"walkForward":{"status":"descriptive_only",
            "folds":[{"selected":"breakout"}]}},{"forwardReview":state},
            now=self.now+timedelta(days=1))
        self.assertEqual(new["candidate"],"momentum")
        self.assertEqual(new["unknownSessions"],1)
        self.assertEqual(new["arms"]["8"]["candidate"]["trades"],0)
        self.assertFalse(new["liveRuleChanged"])
        self.assertEqual(state["attempts"],0)

    def test_complete_future_session(self):
        state=forward.advance([],self.report,None,now=self.now)
        later=self.now+timedelta(days=1)
        local=later.astimezone(forward.ZONE)
        start=int(local.replace(hour=8,minute=0,second=0,microsecond=0).timestamp()*1000)
        rows=[dict(openTime=start+i*60000,open=2000,high=2001,
                   low=1999,close=2000,source="fixture",instrument="XAU/USD",
                   isOpen=False) for i in range(660)]
        score={"trades":1,"tradeEvidence":[{"net":.001}]}
        with patch.object(forward.lab,"evaluate",return_value=score) as evaluate:
            new=forward.advance(rows,{},{"forwardReview":state},now=later)
        self.assertEqual(evaluate.call_count,4)
        self.assertEqual(new["arms"]["24"]["baseline"]["sessions"],1)
        self.assertEqual(new["arms"]["8"]["candidate"]["trades"],1)
        self.assertEqual(new["unknownSessions"],0)
        self.assertEqual(new["status"],"collecting")

    def test_no_source_no_candidate(self):
        self.report.pop("evidence")
        self.assertEqual(forward.advance([],self.report,None,now=self.now)["status"],"awaiting_candidate")

    def test_changed_source_not_scored(self):
        state=forward.advance([],self.report,None,now=self.now)
        later=self.now+timedelta(days=1)
        local=later.astimezone(forward.ZONE)
        start=int(local.replace(hour=8,minute=0,second=0,microsecond=0).timestamp()*1000)
        rows=[dict(openTime=start+i*60000,open=2000,high=2001,low=1999,
                   close=2000,source="other",instrument="XAU/USD",isOpen=False)
              for i in range(660)]
        new=forward.advance(rows,{},{"forwardReview":state},now=later)
        self.assertEqual(new["unknownSessions"],1)
        self.assertEqual(new["arms"]["8"]["candidate"]["sessions"],0)


class PageTest(unittest.TestCase):
    def test_disabled(self):
        self.assertIn("nicht aktiviert",page.render({"enabled":False}).decode())

    def test_escape_report(self):
        snapshot={"enabled":True,"latestReport":{"day":"<script>x</script>",
            "report":{"status":"descriptive_only","evidence":{"bars":2400},
                      "strategies":{"trend":{"holdout":{"netPct":1.2,"trades":5}}},
                      "findings":[{"code":"review_filter_in_independent_forward_cohort",
                                   "policy":"<script>x</script>"}]}}}
        rendered=page.render(snapshot).decode()
        self.assertNotIn("<script>",rendered)
        self.assertIn("&lt;script&gt;",rendered)
        self.assertIn("+1,20 %",rendered)
        self.assertIn("Keine belegte Produktrendite",rendered)


if __name__=="__main__":
    unittest.main()
