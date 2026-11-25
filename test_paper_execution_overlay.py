"""Prospective simulation never converts issuer price observations into broker fills."""
import copy
import unittest

import paper_simulation as sim
import paper_stop_study as stop_study
from paper_execution_overlay import assess_paper_exit
from test_paper_simulation import NOW, ISIN, case, quote, tick
from test_paper_stop_study import StopStudyTests


class PaperExitEvidenceTests(unittest.TestCase):
    def test_gold_model_stop_cannot_be_broker_trigger(self):
        observed = assess_paper_exit(
            isin=ISIN, reason="stop", quote=quote(NOW+30000, 8, 8.1),
            now_ms=NOW+30000, stop_unit="USD/oz", model_stop=90)
        self.assertEqual(observed["state"], "GOLD_MODEL_STOP_NOT_BROKER_TRIGGER")
        self.assertTrue(observed["modelExitBidObserved"])
        self.assertFalse(observed["brokerStopTriggered"])
        self.assertFalse(observed["brokerFillConfirmed"])

    def test_product_stop_rule_requires_original_recent_observation(self):
        q = quote(NOW+30000, 8.7, 8.8)
        product = {"degiroStopRule": {
            "isin": ISIN, "currency": "EUR", "side": "SELL",
            "sourceKind": "owner-reviewed-degiro-order",
            "observedAt": NOW+30000, "triggerBasis": "BID",
            "kind": "STOP_LOSS", "marketOpen": True, "makerVisible": True,
        }}
        result = assess_paper_exit(
            isin=ISIN, reason="stop", quote=q, now_ms=NOW+30000,
            stop_unit="EUR/product", model_stop=9, product=product)
        self.assertEqual(result["state"], "STOP_RESEARCH_TRIGGERED_INDICATIVE_EXIT")
        self.assertTrue(result["brokerStopRuleConfirmed"])
        self.assertFalse(result["brokerFillConfirmed"])
        self.assertFalse(result["brokerOrderSubmitted"])
        stale = copy.deepcopy(product)
        stale["degiroStopRule"]["observedAt"] = NOW-120000
        result = assess_paper_exit(
            isin=ISIN, reason="stop", quote=q, now_ms=NOW+30000,
            stop_unit="EUR/product", model_stop=9, product=stale)
        self.assertEqual(result["state"], "PRODUCT_STOP_RULE_STALE")
        result = assess_paper_exit(
            isin=ISIN, reason="stop", quote=q, now_ms=NOW+30000,
            stop_unit="EUR/product", model_stop=9)
        self.assertEqual(result["state"], "PRODUCT_STOP_RULE_NOT_VERIFIED")

    def test_no_quote_or_wrong_identity_cannot_confirm_exit(self):
        for input_quote in (None, {}, quote(NOW-100000), {**quote(NOW+30000), "isin": "wrong"}):
            with self.subTest(q=input_quote):
                result = assess_paper_exit(
                    isin=ISIN, reason="stop", quote=input_quote,
                    now_ms=NOW+30000, stop_unit="EUR/product", model_stop=9)
                self.assertEqual(result["state"], "MODEL_EXIT_BID_NOT_CURRENT")
                self.assertFalse(result["modelExitBidObserved"])

    def test_prospective_paper_stop_event_gets_independent_overlay(self):
        original = case()
        old_cash = original["cashReleased"]
        stopped = sim.advance_case(original, tick(89), quote(NOW+30000,8,8.1), NOW+30000)
        self.assertEqual(stopped["status"], "closed")
        self.assertEqual(old_cash, 0)
        self.assertEqual(original["status"], "open")
        stop_events = [e for e in stopped["events"] if e["kind"] == "stop"]
        self.assertEqual(len(stop_events), 1)
        evidence = stop_events[0]["executionResearch"]
        self.assertEqual(evidence["state"], "GOLD_MODEL_STOP_NOT_BROKER_TRIGGER")
        self.assertFalse(evidence["brokerFillConfirmed"])
        self.assertTrue(stopped["modelOnly"])
        self.assertFalse(stopped["netReturnKnown"])

    def test_five_stop_study_comparison_preserves_model_result(self):
        fixture = StopStudyTests()
        first = stop_study.create(fixture.case())
        state = fixture.step(first, 30, 105, 11)
        stopped = fixture.step(state, 60, 89, 8)
        self.assertEqual(stopped["variants"]["trailing2"]["status"], "observed-stop")
        self.assertEqual(stopped["variants"]["trailing2"]["executionResearch"]["state"],
                         "PRODUCT_STOP_RULE_NOT_VERIFIED")
        self.assertEqual(stopped["variants"]["fixed"]["executionResearch"]["state"],
                         "GOLD_MODEL_STOP_NOT_BROKER_TRIGGER")
        self.assertFalse(stopped["variants"]["trailing2"]["executionResearch"]["brokerFillConfirmed"])
        self.assertIsNotNone(stopped["variants"]["trailing2"]["modelNetEur"])


if __name__ == "__main__":
    unittest.main()
