import copy
import unittest
from bob_read_evidence import reconcile, summary


def valid_isin(prefix):
    digits = "".join(str(ord(x) - 55) if x.isalpha() else x for x in prefix)
    amount = sum(sum(map(int, str(int(x) * (2 - i % 2)))) for i, x in enumerate(reversed(digits)))
    return prefix + str((-amount) % 10)


ISIN = valid_isin("XXTEST00001")
OTHER = valid_isin("XXTEST00002")
AT = "2026-12-24T07:19:12Z"


class EvidenceTest(unittest.TestCase):
    def setUp(self):
        self.audit = {"readOnly": True, "listUploadedAt": AT, "lastCheckedAt": AT,
                      "items": [{"isin": ISIN, "nativeCurrency": "EUR", "direction": "LONG"}]}
        self.bob = {"schema": "bob-product-observation-v1", "listUploadedAt": AT, "checkedAt": AT,
                    "products": [{"isin": ISIN, "direction": "LONG", "quote": None}]}
        self.depot = {"schema": "snaptrade-degiro-positions-v2", "checkedAt": AT, "positionsAt": AT,
                      "positions": [{"symbol": ISIN, "currency": "EUR"}]}

    def run_reconcile(self):
        return reconcile(self.audit, self.bob, self.depot)

    def test_symbol_is_never_identity(self):
        r = self.run_reconcile()
        self.assertEqual(r["positions"]["noIsin"], 1)
        self.assertEqual(r["positions"]["exactIsinAndCurrency"], 0)
        self.assertEqual(r["products"][0]["currency"], "EUR")
        self.assertFalse(r["live"] or r["tradeApproved"] or r["products"][0]["executableQuote"])

    def test_exact_isin_and_currency(self):
        self.depot["positions"][0]["isin"] = ISIN
        self.assertEqual(self.run_reconcile()["positions"]["exactIsinAndCurrency"], 1)
        self.depot["positions"][0]["currency"] = "CHF"
        self.assertEqual(self.run_reconcile()["positions"]["currencyUnconfirmedOrConflict"], 1)

    def test_cache_quote_currency_conflict(self):
        self.bob["products"][0]["quote"] = {"currency": "CHF"}
        p = self.run_reconcile()["products"][0]
        self.assertIsNone(p["currency"])
        self.assertEqual(p["currencyEvidence"], "CONFLICT")

    def test_missing_currency_is_not_inferred(self):
        self.audit["items"][0].pop("nativeCurrency")
        self.bob["products"][0]["quote"] = {"currency": "EUR"}
        self.assertIsNone(self.run_reconcile()["products"][0]["currency"])

    def test_duplicate_in_either_input(self):
        for obj, key in [(self.audit, "items"), (self.bob, "products")]:
            obj[key].append(copy.deepcopy(obj[key][0]))
            with self.assertRaises(ValueError):
                self.run_reconcile()
            obj[key].pop()

    def test_different_list_rejected(self):
        self.audit["listUploadedAt"] = "2026-12-23T07:00:00Z"
        with self.assertRaises(ValueError):
            self.run_reconcile()

    def test_timezone_required(self):
        self.depot["positionsAt"] = "2026-12-24T07:19:12"
        with self.assertRaises(ValueError):
            self.run_reconcile()

    def test_bad_isin_rejected(self):
        self.bob["products"][0]["isin"] = ISIN[:-1] + str((int(ISIN[-1]) + 1) % 10)
        with self.assertRaises(ValueError):
            self.run_reconcile()

    def test_unmatched_position(self):
        self.depot["positions"][0]["isin"] = OTHER
        self.assertEqual(self.run_reconcile()["positions"]["unmatched"], 1)

    def test_readonly_enforced(self):
        self.audit["readOnly"] = False
        with self.assertRaises(ValueError):
            self.run_reconcile()

    def test_summary_excludes_product_identifiers(self):
        r = summary(self.run_reconcile())
        self.assertNotIn("products", r)
        self.assertNotIn(ISIN, str(r))
        self.assertEqual(r["observedCurrencyCounts"], {"EUR": 1})


if __name__ == "__main__":
    unittest.main()
