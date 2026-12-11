import unittest
from aurum_v4_issuer import project


class IssuerTerms(unittest.TestCase):
    def test_exact_identity_units_contract_clock_and_terminal_priority(self):
        isin = "DE0000000000"
        header = dict(Isin=isin, Id=100, ExchangeCode="CBDE", AssetNMP="XAUUSD", AssetCurrency="USD",
                      Currency="EUR", ProductClassificationId=47, Status=65, MaturityDate=None)
        rows = [dict(Name=k, Value=v, Suffix=u) for k, v, u in (
            ("Isin", isin, ""), ("PutOrCall", "Call", ""), ("Ratio", 10, ":1"),
            ("Strike", 3600, "USD"), ("BarrierTurboCertificate", 3610, "USD"),
            ("IsQuanto", "Nein", ""), ("ClassificationName", "Unlimited Turbo", ""),
            ("StrikeBarrierUpdateTime", "2026-12-11T01:30:00", ""))]
        now = 1797017650000
        run = lambda h, r: project(isin, h, r, now, ["a"*64, "b"*64])
        self.assertEqual(run(header, rows)["ratio"], .1)
        self.assertEqual(run(dict(header, Status=8), rows)["state"], "issuer_inactive_or_barrier")
        self.assertIsNone(run(dict(header, Isin="different"), rows))
        self.assertIsNone(run(header, rows+[rows[0]]))
        self.assertIsNone(run(header, [dict(x, Suffix="EUR") if x["Name"]=="Strike" else x for x in rows]))
        self.assertIsNone(run(header, [dict(x, Value="2026-12-10") if x["Name"]=="StrikeBarrierUpdateTime" else x for x in rows]))
