import unittest
from copy import deepcopy
from bridge import build,time_num,replace_snapshot
from monitor import health,at_read,delta,lifecycle
from test_bridge import fixture,STAMP

NOW=time_num(STAMP)

def snapshot(status="EXECUTED", filled="1", amount="1"):
    f=fixture()
    o=f["snaptrade"]["orders"][0]
    o["status"]=status;o["legs"][0]["filled_quantity"]=filled;o["legs"][0]["total_quantity"]=amount
    return build(f)

class MonitorTest(unittest.TestCase):
    def test_fresh_then_stale(self):
        f=fixture();f["audit"]["items"][0]["sourceObservations"][0].update(bidAt=STAMP,askAt=STAMP)
        s=build(f)
        self.assertTrue(at_read(s,NOW)["products"][0]["quotes"][0]["timestampsFresh"])
        self.assertTrue(at_read(s,NOW+90)["products"][0]["quotes"][0]["timestampsFresh"])
        self.assertFalse(at_read(s,NOW+91)["products"][0]["quotes"][0]["timestampsFresh"])
        self.assertTrue(s["products"][0]["quotes"][0]["timestampsFresh"])
        self.assertEqual(health(s,NOW+91)["productReferenceStates"],{"STALE_OR_FUTURE_REFERENCE_ONLY":1})
    def test_fresh_never_executable(self):
        f=fixture();f["audit"]["items"][0]["sourceObservations"][0].update(bidAt=STAMP,askAt=STAMP)
        h=health(build(f),NOW)
        self.assertEqual(h["productReferenceStates"],{"FRESH_REFERENCE_ONLY":1})
        self.assertEqual(h["productsBrokerExecutableProven"],0)
        self.assertFalse(h["canSubmitOrder"])
        self.assertFalse(h["providerStateFreshnessVerified"])
    def test_future_source_never_promoted(self):
        f=fixture();f["audit"]["items"][0]["sourceObservations"][0].update(bidAt="2026-12-25T10:00:10Z",askAt="2026-12-25T10:00:10Z")
        self.assertEqual(health(build(f),NOW+11)["productReferenceStates"],{"STALE_OR_FUTURE_REFERENCE_ONLY":1})
    def test_clock_rollback(self):
        self.assertEqual(health(snapshot(),NOW-1)["snapshotReadAge"],"FUTURE")
    def test_stale_order_read(self):
        self.assertEqual(health(snapshot(),NOW+4501)["orderReadAge"],"STALE")
    def test_recent_order_history_not_fresh_broker_state(self):
        self.assertEqual(health(snapshot(),NOW)["orderReadAge"],"FRESH")
        self.assertFalse(health(snapshot(),NOW)["providerStateFreshnessVerified"])
    def test_missing_reference(self):
        s=snapshot();s["products"][0]["quotes"]=[]
        self.assertEqual(health(s,NOW)["productReferenceStates"],{"NO_TIMESTAMPED_REFERENCE_PAIR":1})
    def test_wrong_currency_pair(self):
        s=snapshot();s["products"][0]["quotes"][0]["currency"]="CHF"
        self.assertEqual(health(s,NOW)["productReferenceStates"],{"NO_TIMESTAMPED_REFERENCE_PAIR":1})
    def test_excluded(self):
        s=snapshot();s["products"][0]["sourceState"]="excluded-factor"
        self.assertEqual(health(s,NOW)["productReferenceStates"],{"EXCLUDED_OR_TERMINATED":1})
    def test_currency_conflict(self):
        s=snapshot();s["products"][0]["conflicts"]=["CURRENCY_CONFLICT"]
        self.assertEqual(health(s,NOW)["productReferenceStates"],{"CONFLICT":1})
    def test_reported_exec_not_confirmed(self):
        h=health(snapshot(),NOW);self.assertEqual(h["reportedOrderCategories"],{"REPORTED_EXECUTED":1})
        self.assertEqual(h["brokerExecutionVerified"],0)
    def test_partial(self):
        self.assertEqual(lifecycle(snapshot("PARTIAL","1","2")["orders"][0]),("REPORTED_PARTIAL",[]))
    def test_partial_zero(self):
        self.assertIn("PARTIAL_QUANTITY_CONFLICT",lifecycle(snapshot("PARTIAL","0","2")["orders"][0])[1])
    def test_overfill(self):
        self.assertIn("OVERFILL",lifecycle(snapshot("EXECUTED","2","1")["orders"][0])[1])
    def test_exec_shortfill(self):
        self.assertIn("EXECUTED_QUANTITY_CONFLICT",lifecycle(snapshot("EXECUTED","1","2")["orders"][0])[1])
    def test_rejected_with_fill(self):
        self.assertIn("REJECTION_WITH_FILL",lifecycle(snapshot("REJECTED","1","2")["orders"][0])[1])
    def test_unknown_quantity(self):
        self.assertIn("FILL_QUANTITY_UNAVAILABLE",lifecycle(snapshot("PENDING",None,"2")["orders"][0])[1])
    def test_partial_cancel(self):
        self.assertEqual(lifecycle(snapshot("PARTIAL_CANCELED","1","2")["orders"][0]),("REPORTED_TERMINAL",[]))
    def test_unknown_status(self):
        self.assertEqual(lifecycle(snapshot("OTHER","0","1")["orders"][0])[0],"UNKNOWN")
    def test_no_baseline(self):
        self.assertEqual(delta(None,snapshot())["baseline"],"NONE")
    def test_repeated_record(self):
        s=snapshot();d=delta(s,deepcopy(s));self.assertEqual(d["unchanged"],1);self.assertEqual(d["newlyObserved"],0);self.assertEqual(d["changed"],0)
    def test_disappearance_only(self):
        s=snapshot();b=deepcopy(s);b["orders"]=[];d=delta(s,b)
        self.assertEqual(d["noLongerObserved"],1);self.assertEqual(d["warnings"],{})
    def test_new_observation(self):
        s=snapshot();a=deepcopy(s);a["orders"]=[];self.assertEqual(delta(a,s)["newlyObserved"],1)
    def test_transition(self):
        a=snapshot("PENDING","0","2");b=snapshot("PARTIAL","1","2")
        self.assertEqual(delta(a,b)["changed"],1);self.assertEqual(delta(a,b)["warnings"],{})
    def test_terminal_changed_fill_decrease(self):
        d=delta(snapshot(),snapshot("PENDING","0","1"))
        self.assertEqual(d["warnings"],{"TERMINAL_STATUS_CHANGED":1,"REPORTED_FILL_DECREASED":1})
    def test_same_read_conflict_rejected(self):
        with self.assertRaises(ValueError):replace_snapshot(snapshot(),snapshot("PENDING","0","1"))
    def test_late_receipt_separate_from_provider_observation(self):
        s=snapshot();b=deepcopy(s);b["orders"][0]["receiptEvidence"]={"state":"NEW_RECEIPT"}
        self.assertEqual(replace_snapshot(s,b),b)
    def test_identity_changed(self):
        s=snapshot();b=deepcopy(s);b["orders"][0]["legs"][0]["side"]="SELL";b["orders"][0]["currency"]="CHF"
        self.assertEqual(delta(s,b)["warnings"],{"ORDER_IDENTITY_CHANGED":1,"ORDER_CURRENCY_CHANGED":1})

if __name__=="__main__":unittest.main()
