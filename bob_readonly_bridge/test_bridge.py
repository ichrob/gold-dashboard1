import copy, unittest
from bridge import build, compare, summary, replace_snapshot, isin, money
STAMP="2026-12-25T10:00:00+00:00"; BEFORE="2026-12-24T10:00:00+00:00"
# Fictional valid-checksum identifiers; fixed fixture, not a broker product.
def fake(base):
    for i in range(10):
        if isin(base+str(i)): return base+str(i)
I=fake("ZZ000000000"); J=fake("ZZ000000001")
def fixture():
    return {"fetchedAt":STAMP,"audit":{"readOnly":True,"status":"ok","total":1,"lastCheckedAt":STAMP,"listUploadedAt":BEFORE,"items":[{"isin":I,"direction":"LONG","nativeCurrency":"EUR","state":"incomplete","missing":["quote"],"tradeApproved":True,"fieldRecovery":{"observations":{"ko":{"value":100,"conditionVerified":True},"ratio":{"value":"0.1","conditionVerified":True}}},"sourceObservations":[{"bid":"4.01","ask":"4.02","bidAt":BEFORE,"askAt":BEFORE,"isinBound":True,"currency":"EUR"}]}]},"handy":{"revision":35,"receivedAt":BEFORE,"items":[{"isin":I,"currency":"EUR","displayedKo":100,"displayedLeverage":7,"displayedAsk":4.02,"observedAt":BEFORE}]},"snaptrade":{"connection":{"broker":"DEGIRO","type":"read","disabled":False,"allowsTrading":False},"personalFree":True,"ordersReadSucceeded":True,"ordersFetchedAt":STAMP,"orders":[{"brokerage_order_id":"fixture-1","status":"EXECUTED","price_currency":"EUR","order_type":"LIMIT","limit_price":"4.07","time_placed":BEFORE,"legs":[{"instrument":{"isin":I},"action":"BUY","total_quantity":"1","filled_quantity":"1"}]}]}}
def manual(**kw):
    return dict({"brokerOrderRef":"fixture-1","isin":I,"currency":"EUR","side":"BUY","quantity":"1","limit":"4.07"},**kw)
class BridgeTest(unittest.TestCase):
    def test_read_only(self):
        s=build(fixture()); self.assertEqual(summary(s)["products"],1); self.assertFalse(s["products"][0]["tradeApproved"]); self.assertEqual(s["realOrdersCreated"],0)
    def test_historical_data(self):
        p=build(fixture())["products"][0]; self.assertEqual(p["historicalHandy"]["displayedKo"],"100"); self.assertFalse(p["quotes"][0]["timestampsFresh"]);self.assertFalse(p["quotes"][0]["brokerExecutableProven"])
    def test_all_fields(self):
        p=build(fixture())["products"][0]; self.assertEqual(p["terms"]["ratio"]["value"],"0.1");self.assertIsNone(p["terms"]["ko"]["originalAt"])
    def test_fresh_quote_not_broker(self):
        f=fixture(); f["audit"]["items"][0]["sourceObservations"][0].update(bidAt=STAMP,askAt=STAMP); q=build(f)["products"][0]["quotes"][0]; self.assertTrue(q["timestampsFresh"]);self.assertFalse(q["brokerExecutableProven"])
    def test_crossed_quote(self):
        f=fixture(); f["audit"]["items"][0]["sourceObservations"][0]["bid"]="5";self.assertFalse(build(f)["products"][0]["quotes"][0]["pairValid"])
    def test_currency_conflict(self):
        f=fixture();f["handy"]["items"][0]["currency"]="CHF";self.assertTrue(build(f)["products"][0]["currencyConflict"])
    def test_no_currency_guess(self):
        f=fixture();f["audit"]["items"][0]["nativeCurrency"]=None;self.assertIsNone(build(f)["products"][0]["currency"])
    def test_do_not_copy_old_product_into_new_list(self):
        f=fixture();f["audit"]["items"][0]["isin"]=J;self.assertIsNone(build(f)["products"][0]["historicalHandy"])
    def test_new_snapshot(self):
        old=build(fixture());f=fixture();f["audit"]["listUploadedAt"]=STAMP;f["audit"]["items"][0]["isin"]=J;new=build(f);self.assertEqual(replace_snapshot(old,new)["products"][0]["isin"],J)
    def test_same_list_conflict(self):
        old=build(fixture());f=fixture();f["audit"]["items"][0]["isin"]=J
        with self.assertRaises(ValueError):replace_snapshot(old,build(f))
    def test_rollback(self):
        old=build(fixture());f=fixture();f["audit"]["lastCheckedAt"]=BEFORE
        with self.assertRaises(ValueError):replace_snapshot(old,build(f))
    def test_duplicate_products(self):
        f=fixture();f["audit"]["items"]*=2;f["audit"]["total"]=2
        with self.assertRaises(ValueError):build(f)
    def test_duplicate_order(self):
        f=fixture();f["snaptrade"]["orders"]*=2
        with self.assertRaises(ValueError):build(f)
    def test_missing_order_legs(self):
        f=fixture();f["snaptrade"]["orders"][0]["legs"]=[]
        self.assertEqual(compare(build(f),manual())["state"],"INSUFFICIENT_EVIDENCE")
    def test_no_identifiers_no_match(self):
        f=fixture();o=f["snaptrade"]["orders"][0];o.pop("price_currency");o["legs"][0]["instrument"]={"symbol":I}
        result=compare(build(f),manual());self.assertEqual(result["state"],"INSUFFICIENT_EVIDENCE");self.assertEqual(set(result["missing"]),{"isin","currency"})
    def test_reported_order_not_execution(self):
        r=compare(build(fixture()),manual());self.assertEqual(r["state"],"REPORTED_ORDER_MATCH");self.assertFalse(r["executionMatched"])
    def test_bad_side(self):self.assertEqual(compare(build(fixture()),manual(side="SELL"))["state"],"MISMATCH")
    def test_bad_limit(self):self.assertEqual(compare(build(fixture()),manual(limit="5"))["state"],"MISMATCH")
    def test_bad_quantity(self):self.assertEqual(compare(build(fixture()),manual(quantity="2"))["state"],"MISMATCH")
    def test_wrong_currency(self):self.assertEqual(compare(build(fixture()),manual(currency="CHF"))["state"],"MISMATCH")
    def test_wrong_isin(self):self.assertEqual(compare(build(fixture()),manual(isin=J))["state"],"MISMATCH")
    def test_unknown_order(self):self.assertEqual(compare(build(fixture()),manual(brokerOrderRef="other"))["state"],"NOT_OBSERVED")
    def test_multileg(self):
        f=fixture();f["snaptrade"]["orders"][0]["legs"]*=2;self.assertEqual(compare(build(f),manual())["state"],"INSUFFICIENT_EVIDENCE")
    def test_zero_and_nan(self):
        for x in (False,"NaN","Infinity",0,-3,"1e99999"): self.assertIsNone(money(x))
    def test_connection_disabled(self):
        f=fixture();f["snaptrade"]["connection"]["disabled"]=True
        with self.assertRaises(ValueError):build(f)
    def test_connection_trade(self):
        f=fixture();f["snaptrade"]["connection"]["type"]="trade"
        with self.assertRaises(ValueError):build(f)
    def test_no_free_plan(self):
        f=fixture();f["snaptrade"]["personalFree"]=False
        with self.assertRaises(ValueError):build(f)
    def test_order_read_failure(self):
        f=fixture();f["snaptrade"]["ordersReadSucceeded"]=False
        with self.assertRaises(ValueError):build(f)
    def test_source_not_readonly(self):
        f=fixture();f["audit"]["readOnly"]=False
        with self.assertRaises(ValueError):build(f)
    def test_activity_independent(self):
        f=fixture();f["snaptrade"]["activitiesReadSucceeded"]=True;f["snaptrade"]["activities"]=[{"id":"fixture-activity","external_reference_id":"fixture-1","type":"BUY","currency":"CHF","trade_date":BEFORE,"price":"4.07","units":"1"}]
        f["snaptrade"]["orders"][0].pop("price_currency");s=build(f)
        self.assertEqual(summary(s)["activitiesWithCurrency"],1);self.assertFalse(s["activities"][0]["orderCorrelationProven"])
        self.assertEqual(compare(s,manual())["state"],"INSUFFICIENT_EVIDENCE")
    def test_activity_not_read(self):
        f=fixture();f["snaptrade"]["activities"]=[{"id":"fixture-activity","currency":"CHF"}]
        self.assertEqual(summary(build(f))["activities"],0)
    def test_future(self):
        f=fixture();f["audit"]["lastCheckedAt"]="2027-01-01T00:00:00Z"
        with self.assertRaises(ValueError):build(f)
if __name__=="__main__":unittest.main()
