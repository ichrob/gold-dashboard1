"""Regression tests for non-executing DEGIRO execution research."""
import unittest
from datetime import datetime, timezone, timedelta

from degiro_execution_research import (
    listing_venues, stop_execution_scenario, order_rule_review,
    order_lifecycle, knockout_settlement, account_product_permissions,
)

NOW = datetime(2026, 11, 20, 16, 0, tzinfo=timezone.utc)
AT = (NOW-timedelta(seconds=15)).isoformat()
ISIN = "DE000FG4JXV7"
GEN = "2026-11-20T12:00:00Z"


class ExecutionResearchTests(unittest.TestCase):
    def test_same_isin_different_venues_preserves_identity_not_execution(self):
        products = [
            {"isin": ISIN, "isinConfirmed": True, "venue": "Societe Generale OTC",
             "brokerVenueEvidence": {"isin": ISIN, "venue": "Societe Generale OTC",
                                      "listingConfirmed": True, "executionConfirmed": False,
                                      "listUploadedAt": GEN},
             "preferredVenueObserved": True},
            {"isin": ISIN, "venue": "Frankfurt"},
            {"isin": "DE000FG7EPT1", "venue": "Tradegate"},
        ]
        result = listing_venues(products, ISIN, GEN)
        self.assertEqual(result["state"], "MULTIPLE_LISTINGS")
        self.assertEqual(result["sameIsinRows"], 2)
        self.assertEqual(result["preferredVenue"], "Societe Generale OTC")
        self.assertFalse(result["executionConfirmed"])
        products[0]["brokerVenueEvidence"]["listUploadedAt"] = "older"
        self.assertIsNone(listing_venues(products, ISIN, GEN)["preferredVenue"])
        self.assertEqual(listing_venues(products, "INVALID")["state"], "UNKNOWN")

    def test_stop_trigger_does_not_count_as_a_broker_fill(self):
        observed = stop_execution_scenario(
            stop_price=9, stop_kind="STOP_LOSS", trigger_basis="LAST",
            last=8.8, last_at=AT, bid=8.75, bid_at=AT,
            market_open=True, maker_visible=True, now=NOW)
        self.assertEqual(observed["state"], "TRIGGERED_INDICATIVE_EXIT")
        self.assertTrue(observed["stopTriggered"])
        self.assertFalse(observed["brokerFilled"])
        self.assertFalse(observed["orderReleased"])
        self.assertEqual(observed["indicativeExitPrice"], 8.75)
        blocked = stop_execution_scenario(
            stop_price=9, trigger_basis="BID", bid=8.8, bid_at=AT,
            maker_visible=False, market_open=True, now=NOW)
        self.assertEqual(blocked["state"], "MARKET_MAKER_QUOTE_UNCONFIRMED")
        self.assertIsNone(stop_execution_scenario(
            stop_price=9, trigger_basis="AUTO", last=8.8, last_at=AT,
            now=NOW)["indicativeExitPrice"])

    def test_stop_limit_and_quote_freshness_fail_closed(self):
        result = stop_execution_scenario(
            stop_price=9, stop_kind="STOP_LIMIT", stop_limit=8.9,
            trigger_basis="LAST", last=8.8, last_at=AT,
            bid=8.7, bid_at=AT, market_open=True, maker_visible=True, now=NOW)
        self.assertEqual(result["state"], "LIMIT_NOT_MARKETABLE")
        stale = (NOW-timedelta(minutes=2)).isoformat()
        result = stop_execution_scenario(
            stop_price=9, trigger_basis="LAST", last=8, last_at=stale,
            bid=7.8, bid_at=AT, market_open=True, maker_visible=True, now=NOW)
        self.assertEqual(result["state"], "TRIGGER_PRICE_MISSING_OR_STALE")

    def test_tick_lot_and_price_bands_need_explicit_broker_observation(self):
        rules = {"observedForOrder": True, "tickSize": "0.05", "lotSize": 5,
                 "minPrice": "8.00", "maxPrice": "12.00", "marketOpen": True}
        good = order_rule_review(price=10.05, quantity=10, rules=rules, available_cash=200)
        self.assertEqual(good["state"], "MATCHES_KNOWN_RULES")
        self.assertFalse(good["tradeApproved"])
        rejected = order_rule_review(price=10.03, quantity=11, rules=rules,
                                     available_cash=100)
        self.assertEqual(rejected["state"], "INVALID")
        self.assertGreaterEqual(len(rejected["reasons"]), 2)
        unknown = order_rule_review(price=10, quantity=1)
        self.assertEqual(unknown["state"], "UNVERIFIED")

    def test_partial_fills_distinct_from_open_rejected_and_completed(self):
        def event(kind, fill_id=None, quantity=None):
            result = {"orderId": "order-1", "kind": kind,
                      "originalAt": AT, "sourceKind": "broker-execution-receipt"}
            if fill_id:
                result.update(fillId=fill_id, quantity=quantity)
            return result

        events = [event("OPEN"), event("FILL", "one", 2),
                  event("FILL", "one", 2), event("FILL", "two", 3),
                  event("FILLED")]
        result = order_lifecycle(order_id="order-1", requested_quantity=5, events=events)
        self.assertEqual(result["state"], "FILLED")
        self.assertEqual(result["filledQuantity"], 5)
        self.assertEqual(result["remainingQuantity"], 0)
        self.assertTrue(result["executionConfirmed"])
        partial = order_lifecycle(
            order_id="order-1", requested_quantity=5,
            events=[event("FILL", "one", 2), event("CANCELLED")])
        self.assertEqual(partial["state"], "PARTIAL_TERMINAL")
        self.assertEqual(partial["remainingQuantity"], 3)
        conflict = order_lifecycle(
            order_id="order-1", requested_quantity=5,
            events=[event("FILL", "one", 2), event("FILL", "one", 4)])
        self.assertEqual(conflict["state"], "EVIDENCE_CONFLICT")

    def test_knockout_cash_settlement_requires_matching_statement(self):
        amount = knockout_settlement(issuer_terminated=True, knockout_at=AT,
                                     residual_amount=0, residual_currency="EUR")
        self.assertEqual(amount["state"], "RESIDUAL_AMOUNT_KNOWN")
        self.assertEqual(amount["reviewAfter"], "2026-11-27")
        self.assertFalse(amount["cashSettled"])
        paid = knockout_settlement(
            issuer_terminated=True, knockout_at=AT,
            residual_amount=0.3, residual_currency="CHF",
            cash_booking={"sourceKind": "owner-reviewed-cash-statement",
                          "amount": "0.30", "currency": "CHF", "bookedAt": AT})
        self.assertEqual(paid["state"], "SETTLED_BY_STATEMENT")
        self.assertTrue(paid["cashSettled"])
        self.assertEqual(knockout_settlement()["state"],
                         "NOT_TERMINATED_OR_UNCONFIRMED")

    def test_existing_product_audit_exposes_readonly_execution_research(self):
        from degiro_product_audit import build
        from test_degiro_product_audit import feed, provider, NOW as AUDIT_NOW, ISIN as AUDIT_ISIN
        report = build(feed(), {AUDIT_ISIN: provider()}, now_ms=AUDIT_NOW)
        self.assertEqual(report["total"], 1)
        check = report["items"][0]["executionResearch"]
        self.assertFalse(check["tradeApproved"])
        self.assertFalse(check["brokerOrderSubmitted"])
        self.assertFalse(check["listing"]["executionConfirmed"])
        self.assertEqual(check["accountCategory"]["state"], "ACCOUNT_STATUS_UNKNOWN")

    def test_manual_buy_handoff_rejects_only_witnessed_invalid_order_grid(self):
        from degiro_manual_trade_handoff import buy_handoff
        from test_degiro_manual_trade_handoff import approved_review, NOW as REVIEW_NOW
        old = approved_review()
        self.assertEqual(buy_handoff(old, now=REVIEW_NOW)["state"], "MANUAL_BUY_REVIEW")
        witnessed = dict(old, brokerOrderRules={
            "observedForOrder": True, "tickSize": "0.03", "lotSize": 1,
            "marketOpen": True})
        blocked = buy_handoff(witnessed, now=REVIEW_NOW)
        self.assertEqual(blocked["state"], "BLOCKED")
        self.assertEqual(blocked["orderRuleReview"]["state"], "INVALID")
        self.assertFalse(blocked["orderSubmitted"])

    def test_account_permission_never_grants_trading_approval(self):
        observed = {"sourceKind": "owner-reviewed-account-screen",
                    "productGroup": "TURBO", "observedAt": AT,
                    "testResult": "PASSED", "enabled": True}
        result = account_product_permissions(product_group="TURBO", observation=observed, now=NOW)
        self.assertEqual(result["state"], "ACCOUNT_PRECONDITIONS_OBSERVED")
        self.assertFalse(result["tradeApproved"])
        observed["productGroup"] = "WARRANT"
        self.assertEqual(account_product_permissions(
            product_group="TURBO", observation=observed, now=NOW)["state"],
            "ACCOUNT_STATUS_UNKNOWN")
        observed["productGroup"] = "TURBO"
        self.assertEqual(account_product_permissions(
            product_group="TURBO", observation=observed,
            now=NOW+timedelta(hours=25))["state"], "ACCOUNT_STATUS_STALE")

    def test_unreviewed_fills_never_become_confirmed_broker_executions(self):
        events = [{"orderId": "order-2", "kind": "FILL", "fillId": "a",
                   "quantity": 2, "sourceKind": "owner-reviewed-degiro-order",
                   "originalAt": AT},
                  {"orderId": "order-2", "kind": "FILLED",
                   "sourceKind": "owner-reviewed-degiro-order", "originalAt": AT}]
        result = order_lifecycle(order_id="order-2", requested_quantity=2, events=events)
        self.assertEqual(result["state"], "FULLY_OBSERVED_NOT_CONFIRMED")
        self.assertFalse(result["executionConfirmed"])


if __name__ == "__main__":
    unittest.main()
