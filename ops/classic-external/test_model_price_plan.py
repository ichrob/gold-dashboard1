"""Offline synthetic tests; no provider contacts and no ledger writes."""
import copy
import os
import sys
import unittest
from datetime import datetime, timezone
sys.path.insert(0, os.environ["BOB_TEST_CLASSIC_PACKAGE"])
from model_price_plan import plan_model, CAPITAL, CAMPAIGN, VERSION

NOW=int(datetime(2026,12,10,13,0,20,tzinfo=timezone.utc).timestamp()*1000)
def packet(t=NOW,state=None,direction="NEUTRAL",gold=4000.,spot_age=0):
    at=t-spot_age
    bar=(t//900000-1)*900000
    plan={"entry":gold,"stop":gold-10,"target":gold+30,"direction":"LONG","unit":"USD/oz","kind":"candidate"}
    m={"price":gold,"priceFresh":True,"dataAt":at,"ready":True,"direction":direction,"analysisBarAt":bar,
      "learningPolicy":"entry-filter-v2-guarded:baseline","ruleVersion":"intraday-trend-follow-v7","plan":plan if direction=="LONG" else None,
      "session":{"entryAllowed":True},"score":80,"atr":4.,
      "trendContext":{"available":True,"intact":True,"direction":"LONG"}}
    ends={p:t+86400000 for p in CAPITAL} if not state else {p:a["endAt"] for p,a in state["accounts"].items()}
    terms={"DE000TEST009":{"contractClockVersion":2,"currency":"EUR","underlying":"XAU/USD","checked":NOW-60000,
      "direction":"LONG","strike":3500.,"ko":3500.,"ratio":.01,"termsBasis":"dated-issuer","termsDate":"2026-12-10","validBefore":None}}
    sample={"now":t,"classicMarket":m,"classicPolicy":{"issuedAt":t-1000,"expiresAt":t+60000,
      "sourceDigest":"2337776158b70c355fe7093c750988eb34f7f8d0c0a80a92b980254993fc341b"},
      "classicInputStatus":"policy-confirmed","spots":{"xaus":gold,"estimated":False,"is_genuine_xauusd_spot":True,
      "spot_price_as_of":datetime.fromtimestamp(at/1000,timezone.utc).isoformat()},
      "monitoring":{p:m for p,a in (state or {}).get("accounts",{}).items() if a["position"]}}
    return {"state":state,"ends":ends,"scheduledTime":(t//60000)*60000,"sample":sample,"terms":terms,"fx":{"source":"BiQuote EUR/USD","rate":.9,"at":at}}
class TestModel(unittest.TestCase):
    def test_all_eight_neutral(self):
        r=plan_model(packet())
        self.assertEqual(r["checked"],8);self.assertEqual(r["priceCount"],1)
        self.assertEqual(r["state"]["campaign"],CAMPAIGN)
        self.assertEqual({p:a["cash"] for p,a in r["state"]["accounts"].items()},CAPITAL)
        self.assertTrue(all(a["status"]=="waiting" for a in r["state"]["accounts"].values()))
        self.assertFalse(r["realOrders"])
    def test_next_minute_and_duplicate(self):
        r=plan_model(packet())["state"]
        self.assertEqual(plan_model(packet(NOW+60000,r))["checked"],8)
        with self.assertRaises(ValueError):plan_model(packet(NOW,r))
    def test_entry_costs_no_venue_assertion(self):
        r=plan_model(packet(direction="LONG"))
        a=r["state"]["accounts"]["normal1000dec"];p=a["position"]
        self.assertIsNotNone(p)
        self.assertAlmostEqual(a["cash"]+p["units"]*p["entryModelPrice"]+a["fees"],1000)
        self.assertTrue(all(e["modelOnly"] and not e["executable"] for e in r["events"]["normal1000dec"]))
        self.assertNotIn("bid",p);self.assertNotIn("ask",p)
    def test_observed_stop_and_unknown_gap(self):
        st=plan_model(packet(direction="LONG"))["state"]
        r=plan_model(packet(NOW+60000,st,"LONG",3989.))
        a=r["state"]["accounts"]["normal1000dec"]
        self.assertIsNone(a["position"]); self.assertEqual(a["exits"],1)
        self.assertLess(a["cash"],1000)
        r=plan_model(packet(NOW+120000,st,"LONG",4020.))
        a=r["state"]["accounts"]["normal1000dec"]
        self.assertEqual(a["status"],"unresolved");self.assertIsNone(a["equity"]);self.assertEqual(a["unknown"],1)
        self.assertEqual(a["exits"],0)
    def test_fail_closed_inputs(self):
        for mutate in [lambda x:x["sample"]["spots"].update(estimated=True),
           lambda x:x["fx"].update(at=NOW-16000),
           lambda x:x["terms"]["DE000TEST009"].update(validBefore=NOW),
           lambda x:x["terms"]["DE000TEST009"].update(contractClockVersion=1),
           lambda x:x["sample"]["classicPolicy"].update(expiresAt=NOW)]:
            x=packet();mutate(x)
            with self.assertRaises(ValueError):plan_model(x)
    def test_no_entry_after_reaching_day_loss_or_bar(self):
        st=plan_model(packet())["state"]
        st["accounts"]["normal1000dec"]["cash"]=960.
        r=plan_model(packet(NOW+60000,st,"LONG"))
        self.assertEqual(r["state"]["accounts"]["normal1000dec"]["reason"],"day-loss-gate")
    def test_ko_crossing_not_fabricated_zero(self):
        st=plan_model(packet(direction="LONG"))["state"]
        r=plan_model(packet(NOW+60000,st,"LONG",3400.))
        a=r["state"]["accounts"]["normal1000dec"]
        self.assertEqual(a["status"],"unresolved");self.assertEqual(a["exits"],0);self.assertIsNone(a["equity"])
if __name__=="__main__":unittest.main()
