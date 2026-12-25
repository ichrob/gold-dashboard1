import unittest, hashlib, copy
from test_bridge import fixture, I, J, BEFORE, STAMP
from bridge import build,compare,summary
from receipt_evidence import parse_agentmail
REF="11111111-2222-3333-aaaa-444444444444"
def complete():
    f=fixture()
    o=f["snaptrade"]["orders"][0];o["brokerage_order_id"]=REF;o.pop("price_currency");o["legs"][0]["instrument"]={};o["legs"][0]["filled_quantity"]=None
    o["time_executed"]=BEFORE
    f["receipts"]=[{"source":"AGENTMAIL_DEGIRO_CONFIRMATION_HTML","reviewStatus":"PENDING_REVIEW","senderDomainObserved":"degiro.com","senderAuthenticated":False,"receivedAt":STAMP,
        "orderIdDigest":hashlib.sha256(REF.encode()).hexdigest(),"isin":I,"currency":"EUR","side":"BUY","quantity":1,"executionPrice":4.05,"executedLocal":"24.12.2026 11:00:00","timezoneConfirmed":False}]
    return f
def compare_manual(s):
    return compare(s,{"brokerOrderRef":REF,"isin":I,"currency":"EUR","side":"BUY","quantity":"1","limit":"4.07"})
class ReceiptTest(unittest.TestCase):
    def test_exact_digest(self):
        s=build(complete());o=s["orders"][0];self.assertEqual(summary(s)["receiptIdentityMatches"],1);self.assertIsNone(o["currency"]);self.assertIsNone(o["legs"][0]["isin"]);self.assertEqual(o["receiptEvidence"]["currency"],"EUR");self.assertFalse(o["receiptEvidence"]["independentExecutionVerified"])
    def test_historical_comparison(self):
        r=compare_manual(build(complete()));self.assertEqual(r["state"],"HISTORICAL_RECEIPT_IDENTITY_MATCH");self.assertFalse(r["executionMatched"])
    def test_order_reference_not_equal(self):
        f=complete();f["receipts"][0]["orderIdDigest"]="0"*64
        self.assertEqual(compare_manual(build(f))["state"],"INSUFFICIENT_EVIDENCE")
    def test_rejected_order(self):
        f=complete();f["snaptrade"]["orders"][0]["status"]="REJECTED"
        self.assertEqual(build(f)["orders"][0]["receiptEvidence"]["state"],"RECEIPT_CONFLICT")
    def test_ambiguous_duplicate(self):
        f=complete();f["receipts"]*=2;self.assertEqual(build(f)["orders"][0]["receiptEvidence"]["state"],"AMBIGUOUS_RECEIPTS")
    def test_side_conflict(self):
        f=complete();f["receipts"][0]["side"]="SELL";self.assertEqual(build(f)["orders"][0]["receiptEvidence"]["conflicts"],["side"])
    def test_quantity_conflict(self):
        f=complete();f["receipts"][0]["quantity"]=2;self.assertIn("quantity",build(f)["orders"][0]["receiptEvidence"]["conflicts"])
    def test_currency_conflict(self):
        f=complete();f["snaptrade"]["orders"][0]["price_currency"]="CHF";self.assertIn("currency",build(f)["orders"][0]["receiptEvidence"]["conflicts"])
    def test_identity_conflict(self):
        f=complete();f["snaptrade"]["orders"][0]["legs"][0]["instrument"]={"isin":J};self.assertIn("isin",build(f)["orders"][0]["receiptEvidence"]["conflicts"])
    def test_price_conflict(self):
        f=complete();f["snaptrade"]["orders"][0]["execution_price"]="4.00";self.assertIn("order_execution_price",build(f)["orders"][0]["receiptEvidence"]["conflicts"])
    def test_date_conflict(self):
        f=complete();f["receipts"][0]["executedLocal"]="20.12.2026 11:00:00";self.assertIn("execution_date",build(f)["orders"][0]["receiptEvidence"]["conflicts"])
    def test_stop_receipt(self):
        f=complete();o=f["snaptrade"]["orders"][0];o["order_type"]="STOP";o["stop_price"]="3.50";o.pop("limit_price")
        s=build(f)
        r=compare(s,{"brokerOrderRef":REF,"isin":I,"currency":"EUR","side":"BUY","quantity":"1","orderType":"STOP","stop":"3.5"})
        self.assertEqual(r["state"],"HISTORICAL_RECEIPT_IDENTITY_MATCH");self.assertFalse(r["executionMatched"])
    def test_stop_missing_reference(self):
        f=complete();o=f["snaptrade"]["orders"][0];o["order_type"]="STOP";o.pop("limit_price")
        s=build(f)
        self.assertEqual(compare(s,{"brokerOrderRef":REF,"isin":I,"currency":"EUR","side":"BUY","quantity":"1","orderType":"STOP","stop":"3.5"})["state"],"INSUFFICIENT_EVIDENCE")
    def test_stop_price_wrong(self):
        f=complete();o=f["snaptrade"]["orders"][0];o["order_type"]="STOP";o["stop_price"]="3.5";o.pop("limit_price")
        self.assertEqual(compare(build(f),{"brokerOrderRef":REF,"isin":I,"currency":"EUR","side":"BUY","quantity":"1","orderType":"STOP","stop":"3.6"})["state"],"MISMATCH")
    def test_extra_price_invalid(self):
        self.assertEqual(compare(build(complete()),{"brokerOrderRef":REF,"isin":I,"currency":"EUR","side":"BUY","quantity":"1","orderType":"STOP","limit":"4.07","stop":"3.5"})["state"],"INVALID_REFERENCE")
    def test_bad_sender(self):
        f=complete();f["receipts"][0]["senderDomainObserved"]="example.org";self.assertEqual(build(f)["orders"][0]["receiptEvidence"]["state"],"INVALID_RECEIPT")
    def test_fake_confirmation(self):
        self.assertIsNone(parse_agentmail({"from":"foo@other.example","labels":["received"],"subject":"DEGIRO - Transaktionsbestätigung: Kauf","html":"ok"},lambda *_:None,lambda x:x))
    def test_missing_auth_preserved(self):
        f=complete();s=build(f);e=s["orders"][0]["receiptEvidence"];self.assertIs(e["senderAuthenticated"],False);self.assertIs(e["timezoneConfirmed"],False);self.assertIs(s["orders"][0]["executionMatched"],False)
    def test_conflict_blocks_comparison(self):
        f=complete();f["receipts"][0]["side"]="SELL"
        s=build(f);self.assertEqual(compare_manual(s)["state"],"RECEIPT_CONFLICT")
    def test_ambiguity_blocks_comparison(self):
        f=complete();f["receipts"]*=2
        self.assertEqual(compare_manual(build(f))["state"],"AMBIGUOUS_RECEIPTS")
    def test_excluded_unknown_currency_not_candidate_gap(self):
        f=complete();f["audit"]["total"]=2
        f["audit"]["items"].append({"isin":J,"state":"excluded-factor","direction":"LONG"})
        r=summary(build(f));self.assertEqual(r["products"],2);self.assertEqual(r["knownCurrency"],1)
        self.assertEqual(r["nonExcludedNonTerminatedProducts"],1);self.assertEqual(r["nonExcludedNonTerminatedWithCurrency"],1)
    def test_unknown_currency_blocked(self):
        f=complete();f["receipts"][0]["currency"]="UNKNOWN";self.assertEqual(build(f)["orders"][0]["receiptEvidence"]["state"],"INVALID_RECEIPT")
if __name__=="__main__":unittest.main()
