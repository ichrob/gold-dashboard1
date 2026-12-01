"""Decision-learning samples retain uncertainty and cannot authorize deletion."""
import unittest
from datetime import datetime, timezone, timedelta
import storage_decision_learning as learning


class DecisionLearningTests(unittest.TestCase):
    def setUp(self):
        self.slot=int(datetime(2026,11,25,tzinfo=timezone.utc).timestamp())
        _, self.hour, _=learning._window(self.slot)

    def row(self, hour=None, direction="LONG", shadow="SHORT", version=learning.RULE,
            valid=True, missing=False):
        hour=self.hour if hour is None else hour
        at=hour.timestamp()*1000+1000
        truths=[{"at":at+h*60000,"price":101} for h in learning.HORIZONS]
        if missing:
            truths[1]=None
        return (hour,at,100,valid,version,direction,shadow,*truths)

    def test_paired_outcomes_and_unknowns(self):
        result=learning.summarize([self.row(),self.row(self.hour+timedelta(hours=1),
            direction="NEUTRAL",shadow="LONG",missing=True),
            self.row(self.hour+timedelta(hours=2),version="legacy")],self.slot)
        self.assertEqual(result["day"],"2026-11-23")
        self.assertEqual(result["observedHours"],3)
        self.assertEqual(result["otherRuleHours"],1)
        a=result["horizons"]["15"]
        self.assertEqual(a["active"]["favorable"],1)
        self.assertEqual(a["active"]["neutral"],1)
        self.assertEqual(a["shadow"]["unfavorable"],1)
        self.assertEqual(a["activeBetter"],1)
        self.assertEqual(a["shadowBetter"],1)
        self.assertEqual(a["neutralShadowFavorable"],1)
        self.assertEqual(result["horizons"]["240"]["neutralShadowUnfavorable"],0)
        self.assertIn("investigate-missing-followup-evidence",result["reviewSuggestions"])
        self.assertEqual(result["horizons"]["60"]["active"]["missing"],1)
        self.assertEqual(result["horizons"]["60"]["paired"],1)
        self.assertFalse(result["netProfitVerified"])
        self.assertEqual(learning.project(result),result)

    def test_missing_start_and_outside_horizon_not_success(self):
        bad=list(self.row())
        bad[7]={"price":101,"at":bad[1]+15*60000-1}
        result=learning.summarize([tuple(bad),self.row(
            self.hour+timedelta(hours=1),valid=False)],self.slot)
        self.assertEqual(result["horizons"]["15"]["active"]["missing"],2)
        self.assertEqual(result["horizons"]["60"]["paired"],1)
        self.assertFalse(result["deletionAuthorized"])

    def test_duplicate_hours_and_projection_reject_bad_claims(self):
        row=self.row()
        with self.assertRaises(ValueError):
            learning.summarize([row,row],self.slot)
        result=learning.summarize([row],self.slot)
        result["deletionAuthorized"]=True
        self.assertFalse(learning.project(result)["deletionAuthorized"])
        result["horizons"]["15"]["active"]["favorable"]=2
        self.assertEqual(learning.project(result)["status"],"not-observed")

    def test_selection_does_not_require_forward_outcomes(self):
        chosen, outcomes=learning._SQL.split("FROM chosen c")
        self.assertNotIn("bob_decision_outcomes",chosen)
        self.assertIn("LEFT JOIN bob_decision_outcomes",outcomes)
        self.assertIn("ORDER BY recorded_at,id LIMIT 1",chosen)
        self.assertEqual(learning.summarize([],self.slot)["status"],"not-observed")


if __name__=="__main__":
    unittest.main()
