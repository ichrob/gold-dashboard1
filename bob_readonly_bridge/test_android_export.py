import unittest
from copy import deepcopy
from bridge import build,time_num
from monitor import health
from test_bridge import fixture,STAMP
from export_android import render

class ExportTest(unittest.TestCase):
    def setUp(self):
        self.h=health(build(fixture()),time_num(STAMP))
    def test_allow_only_aggregate(self):
        s=render(self.h)
        self.assertTrue(s.startswith("BOB-READONLY-MONITOR/3\n"))
        self.assertIn("realOrdersCreated=0",s)
        self.assertNotIn("fixture-1",s)
        self.assertNotIn("ISIN",s)
        self.assertNotIn("4.07",s)
    def test_deny_trading(self):
        for k in ("canSubmitOrder","providerStateFreshnessVerified","realOrdersCreated","brokerExecutionVerified","productsBrokerExecutableProven"):
            h=deepcopy(self.h);h[k]=True
            with self.subTest(k=k),self.assertRaises(ValueError):render(h)
    def test_unknown_category(self):
        h=deepcopy(self.h);h["reportedOrderCategories"]["OTHER"]=1
        with self.assertRaises(ValueError):render(h)
    def test_invalid_count(self):
        for x in (True,-1,1001,1.2):
            h=deepcopy(self.h);h["productReferenceStates"]["FRESH_REFERENCE_ONLY"]=x
            with self.subTest(x=x),self.assertRaises(ValueError):render(h)
    def test_missing_original_time(self):
        h=deepcopy(self.h);h["productAuditAt"]=None
        with self.assertRaises(ValueError):render(h)
    def test_future(self):
        h=deepcopy(self.h);h["orderReadAt"]="2027-01-01T00:00:00Z"
        with self.assertRaises(ValueError):render(h)
    def test_total_coverage(self):
        h=deepcopy(self.h);h["productReferenceStates"]["FRESH_REFERENCE_ONLY"]=1000
        with self.assertRaises(ValueError):render(h)
    def test_unavailable(self):
        h=deepcopy(self.h);h["scope"]="UNKNOWN"
        with self.assertRaises(ValueError):render(h)
if __name__=="__main__":unittest.main()
