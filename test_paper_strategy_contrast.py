"""Deterministic offline contrast checks; no quotes, account API, DB or network."""
import copy
import json
import unittest

import paper_profit_summary as summary
import paper_strategy_contrast as contrast


def example(profile,capital,equity,profit,fee,start,checked,validation_cases,
            validation_net,unpriced):
    return dict(profile=profile,status="running",initialCapital=capital,
                equity=equity,cash=equity,totalProfit=profit,
                costsDebitedEur=fee,startAt=start,checkedAt=checked,
                forwardValidation=dict(
                    version=summary.FORWARD_VERSION,startedAt=start,
                    validationAt=start+86400000,excluded=2,calibration={},
                    validation=dict(cases=validation_cases,netEur=validation_net,
                                    grossEur=validation_net+2)),
                modelExitReview=dict(status="observed",readOnly=True,
                    cumulative=dict(reviewed=3,modeledEvaluated=3-unpriced,
                                    modelNetEur=20.,modelLosses=0,
                                    unpriced=unpriced),
                    recentSample=dict(reviewed=3,modeledWins=1,modeledLosses=0,
                                      modeledFlat=0,unpriced=unpriced),
                    recentExitReasons=dict(other=2,**{"time-exit":1}),
                    lastAt=checked),
                privateToken="NEVER-EXPOSE",isin="DO-NOT-EXPOSE")


class ContrastTests(unittest.TestCase):
    def setUp(self):
        self.a=example("ema3000nov",3000,3286.25623,286.25623,
                       20.70377,1794427516676,1795456821171,2,-14.1475,2)
        self.b=example("early1000dec",1000,925.52277,-74.47723,
                       7.77723,1794908827475,1795456821171,1,12.2416,2)

    def test_observed_but_unpaired_and_model_only(self):
        before=copy.deepcopy([self.a,self.b])
        out=summary.snapshot([self.a,self.b])
        self.assertEqual([self.a,self.b],before)
        view=out["strategyContrast"]
        self.assertEqual(view["status"],"descriptive-only")
        self.assertEqual(view["profiles"],list(contrast.PROFILES))
        self.assertAlmostEqual(view["modelReturnGapPercentagePoints"],16.9896,places=3)
        self.assertFalse(view["strategyWinnerConfirmed"])
        self.assertFalse(view["causalAdvantageVerified"])
        self.assertFalse(view["originalProductNetVerified"])
        self.assertFalse(view["automaticallyChangePolicies"])
        self.assertIn("different-initial-capital",view["reasonCodes"])
        self.assertIn("different-start-times",view["reasonCodes"])
        self.assertIn("unpaired-entries-and-exits",view["reasonCodes"])
        self.assertIn("insufficient-forward-validation-cases",view["reasonCodes"])
        self.assertIn("unpriced-exit-reflections",view["reasonCodes"])
        self.assertAlmostEqual(view["accounts"][0]["modelProfitBeforeAssumedDebitsEur"],306.96)
        self.assertAlmostEqual(view["accounts"][1]["modelProfitBeforeAssumedDebitsEur"],-66.70)
        self.assertEqual(view["accounts"][0]["forwardValidation"]["cases"],2)
        self.assertEqual(view["accounts"][1]["forwardValidation"]["cases"],1)
        result=json.dumps(view,allow_nan=False)
        self.assertNotIn("NEVER-EXPOSE",result)
        self.assertNotIn("DO-NOT-EXPOSE",result)

    def test_missing_or_inconsistent_snapshot_fails_closed(self):
        self.assertEqual(contrast.compare([])["status"],"unavailable")
        inconsistent=copy.deepcopy(self.a)
        inconsistent["totalProfit"]=999
        out=summary.snapshot([inconsistent,self.b])
        self.assertEqual(out["strategyContrast"]["status"],"unavailable")
        self.assertIsNone(out["strategyContrast"].get("modelReturnGapPercentagePoints"))
        self.assertFalse(out["strategyContrast"]["strategyWinnerConfirmed"])

    def test_no_false_validation_pass_on_large_unpaired_samples(self):
        for candidate in (self.a, self.b):
            candidate["forwardValidation"]["validation"]["cases"]=100
            candidate["forwardValidation"]["calibration"]={
                "cases": 100, "netEur": 10., "grossEur": 13.}
        # Even large independent samples do not establish matched entries/exits.
        out=summary.snapshot([self.a,self.b])["strategyContrast"]
        self.assertNotIn("insufficient-forward-validation-cases",out["reasonCodes"])
        self.assertIn("unpaired-entries-and-exits",out["reasonCodes"])
        self.assertFalse(out["causalAdvantageVerified"])

    def test_bad_costs_and_nonfinite_values_not_coerced(self):
        self.b["costsDebitedEur"]=float("nan")
        out=summary.snapshot([self.a,self.b])["strategyContrast"]
        self.assertEqual(out["status"],"unavailable")
        json.dumps(out,allow_nan=False)

    def test_no_broker_or_trading_action_deps(self):
        self.assertFalse(hasattr(contrast,"place_order"))
        self.assertFalse(hasattr(contrast,"execute_trade"))
        self.assertEqual(contrast.PROFILES,("ema3000nov","early1000dec"))


if __name__ == "__main__":
    unittest.main()
