"""Cross-language fixed contract and failure cases, never broker connectivity."""
import json
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import bob_order_flow as flow

ROOT = Path(__file__).resolve().parent
LAB = ROOT / "bob_order_flow_lab"
JAVA = ROOT / "android_companion/app/src/main/java/ch/bob/degirocompanion/SharedOfflineOrderContract.java"


class OrderFlowTests(unittest.TestCase):
    def test_preparation_exact(self):
        p = flow.prepare()
        self.assertEqual(p["quantity"] * p["limitMinor"] + p["remainingBeforeFeesMinor"], p["budgetMinor"])
        self.assertTrue(flow.review(p["contract"], p["sha256"]))
        self.assertFalse(p["feesModeled"])

    def test_currency_quantity_or_limit_changes_fail(self):
        for old, new in (("EUR", "CHF"), ("|1|", "|2|"), ("407", "408"), ("BUY_PAPER", "BUY_LIVE"), ("FIXTURE-LOCAL-BUDGET", "REAL")):
            s = flow.PREPARATION.replace(old, new)
            self.assertFalse(flow.review(s, flow.digest(s)))

    def test_bad_checksum_fails(self):
        self.assertFalse(flow.review(flow.PREPARATION, "0" * 64))
        self.assertFalse(flow.review(None, None))

    def test_paper_outcomes(self):
        for outcome in flow.OUTCOMES:
            with self.subTest(outcome=outcome):
                r = flow.run(outcome)
                self.assertEqual(r["paperFilledQuantity"], int(outcome == "FILLED"))
                self.assertEqual(r["paperJournalCount"], int(outcome == "FILLED"))
                self.assertEqual(r["realOrders"], 0)
                self.assertFalse(r["brokerConnected"])
                self.assertEqual(r["realOrderStatus"], "NOT_OBSERVED")

    def test_repeat_is_independent_and_one_fill(self):
        first = flow.run("FILLED")
        self.assertEqual(first, flow.run("FILLED"))
        self.assertEqual(first["paperJournalCount"], 1)
        first["paperFilledQuantity"] = 99
        self.assertEqual(flow.run("FILLED")["paperFilledQuantity"], 1)

    def test_unknown_not_filled(self):
        self.assertEqual(flow.run("UNKNOWN")["paperFilledQuantity"], 0)
        self.assertEqual(flow.run("UNKNOWN")["paperJournalCount"], 0)

    def test_wrong_outcome_and_unverified_click(self):
        for bad in ("LIVE", "", None, True, 1):
            with self.assertRaises(ValueError):
                flow.run(bad)
        with self.assertRaises(ValueError):
            flow.proof("FILLED", False)
        with self.assertRaises(ValueError):
            flow.proof("FILLED", 1)

    def test_no_network_in_flow(self):
        with patch("socket.socket.connect", side_effect=AssertionError("network")), patch("socket.getaddrinfo", side_effect=AssertionError("DNS")):
            for outcome in flow.OUTCOMES:
                flow.run(outcome)

    def test_cross_runtime(self):
        with tempfile.TemporaryDirectory() as tmp:
            subprocess.run(["java", str(LAB / "Compile.java"), "-d", tmp,
                            str(JAVA), str(LAB / "OwnerOfflineReview.java"), str(LAB / "OrderFlowHarness.java")],
                           check=True, timeout=45)
            for outcome in flow.OUTCOMES:
                r = flow.run(outcome)
                out = subprocess.run(["java", "-cp", tmp, "ch.bob.orderflowlab.OrderFlowHarness",
                                      r["contract"], r["sha256"], outcome, r["proof"], r["proofSha256"]],
                                     check=True, timeout=10, capture_output=True, text=True)
                self.assertEqual(out.stdout.strip(), f"BOB_SHARED_PAPER_PROOF {outcome} {r['proofSha256']}")
                print(out.stdout.strip())


if __name__ == "__main__":
    unittest.main()
