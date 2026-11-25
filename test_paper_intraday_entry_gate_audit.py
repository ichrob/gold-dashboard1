"""Prospective, data-minimal paper entry-gate auditing tests; offline only."""
import copy
import json
import unittest

import independent_intraday_paper as paper
from test_independent_intraday_paper import fixture, next_spot, NOW

class AuditTests(unittest.TestCase):
    def test_each_paper_check_counted_once_and_no_trade_fabrication(self):
        bundle,market=fixture("LONG")
        before=paper.seed(NOW)
        untouched=copy.deepcopy(before)
        first=paper.advance(before,bundle,market,NOW)
        self.assertEqual(before,untouched)
        for name in paper.PROFILES:
            a=first["accounts"][name]
            audit=a["gateAudit"]
            self.assertEqual(audit["checks"],1)
            self.assertEqual(sum(audit["categories"].values()),1)
            self.assertEqual(audit["localDay"],"2026-11-23")
            if name in ("early800","flex1000"):
                self.assertEqual(audit["entryEvents"],1)
                self.assertEqual(a["entries"],1)
            else:
                self.assertEqual(audit["entryEvents"],0)
                self.assertEqual(a["entries"],0)
                self.assertEqual(audit["lastCode"],"awaiting-new-signal-after-gap")
        same=paper.advance(first,bundle,market,NOW)
        self.assertEqual(first,same)
        # A monitoring tick is not a second entry or a new opportunity.
        later=paper.advance(first,next_spot(bundle,NOW+10000,
                          bundle["spots"]["xaus"]+.05),market,NOW+11000)
        for name in ("early800","flex1000"):
            audit=later["accounts"][name]["gateAudit"]
            self.assertEqual(audit["checks"],2)
            self.assertEqual(audit["entryEvents"],1)
            self.assertEqual(audit["categories"].get("model-position"),2)
            self.assertEqual(later["accounts"][name]["entries"],1)

    def test_gap_counts_once_across_independent_epoch_restart(self):
        bundle,market=fixture("LONG")
        first=paper.advance(paper.seed(NOW),bundle,market,NOW)
        gap=paper.advance(first,next_spot(bundle,NOW+99000,
                          bundle["spots"]["xaus"]+20),market,NOW+100000)
        for name in ("early800","flex1000"):
            a=gap["accounts"][name]
            self.assertEqual(a["gateAudit"]["unknownOutcomeEvents"],1)
            self.assertEqual(a["gateAudit"]["checks"],2)
            self.assertEqual(a["exits"],0)
            self.assertTrue(a["position"]["unresolved"])
        resumed=paper.advance(gap,next_spot(bundle,NOW+110000,
                           bundle["spots"]["xaus"]+20),market,NOW+111000)
        for name in ("early800","flex1000"):
            a=resumed["accounts"][name]
            self.assertEqual(a["priorEpochs"],1)
            self.assertIsNone(a["position"])
            self.assertEqual(a["gateAudit"]["checks"],3)
            self.assertEqual(a["gateAudit"]["unknownOutcomeEvents"],1)
            self.assertEqual(a["gateAudit"]["entryEvents"],1)
            self.assertEqual(a["gateAudit"]["epochRestartEvents"],1)
            self.assertEqual(a["archivedExits"],0)
            self.assertEqual(a["archivedInconclusive"],1)
        duplicate=paper.advance(resumed,bundle,market,NOW+111000)
        self.assertEqual(duplicate,resumed)

    def test_report_contains_only_approved_codes_and_no_private_input(self):
        bundle,market=fixture("SHORT")
        result=paper.advance(paper.seed(NOW),bundle,market,NOW)
        class Conn:
            def execute(self,*args):return self
            def fetchone(self):return (result,)
        view=paper.report(Conn())
        self.assertEqual(view["accountCount"],len(paper.PROFILES))
        self.assertFalse(view["realOrders"])
        self.assertFalse(view["productProfitVerified"])
        for a in view["accounts"]:
            v=a["entryGateAudit"]
            self.assertEqual(v["status"],"observed")
            self.assertEqual(v["checks"],1)
            self.assertEqual(sum(v["categories"].values()),1)
            self.assertFalse(v["tradeApproval"])
            self.assertFalse(v["brokerFillVerified"])
            self.assertIn("not-unique-trade-opportunities",v["scope"])
        safe=json.dumps(view,allow_nan=False)
        for needle in ("original-expensive-private-url", "secret-key-value"):
            self.assertNotIn(needle,safe)
        self.assertNotIn("isin",safe.lower())

    def test_unrecognized_evidence_is_not_reported_as_a_raw_string(self):
        a={"localDay":"2026-11-23","checks":1,"categories":{"other-or-unclassified":1},
           "entryEvents":0,"exitEvents":0,"unknownOutcomeEvents":0,
           "epochRestartEvents":0,"lastAt":NOW,
           "lastCode":"private-not-for-publication"}
        result=paper._gate_report(a)
        self.assertEqual(result["lastCode"],"other-or-unclassified")
        self.assertNotIn("private-not-for-publication",json.dumps(result))
        a["categories"]={"leaked-execution-info":1}
        self.assertEqual(paper._gate_report(a)["status"],"not-yet-observed")
        a["categories"]={"source-or-candle":2}
        self.assertEqual(paper._gate_report(a)["status"],"not-yet-observed")

    def test_categories_keep_ema_and_direction_differences_explicit(self):
        self.assertEqual(paper._gate_category(paper._gate_code("ema-over-1p5-atr")),
                         "ema-distance")
        self.assertEqual(paper._gate_category(paper._gate_code("no-15m-alignment")),
                         "trend-confirmation")
        self.assertEqual(paper._gate_category(paper._gate_code("daily-loss-cap")),
                         "risk-budget")
        self.assertEqual(paper._gate_code("DE000SECRETX"),"other-or-unclassified")


if __name__ == "__main__":
    unittest.main()
