import os
import unittest
from types import SimpleNamespace
from unittest.mock import patch
import paper_research_transition as transition
import paper_simulation


PROFILE="normal1000nov"
NOW=1795590000000
POLICY={"id":PROFILE}


def control():
    return dict(portfolio=PROFILE,startAt=1,enabled=True,initialCapital=1000,
                cash=1000,equity=1000,realizedProfit=0,
                researchTransition=dict(version=transition.VERSION,profile=PROFILE,
                    state="no_new_entries",approvedAt=NOW-1,
                    archiveReceiptSha256="a"*64,equivalenceReceiptSha256="b"*64,
                    ownerApprovalSha256="c"*64))


class Connection:
    def __init__(self, active=None):
        self.control=control()
        self.active=active
        self.calls=[]
    def execute(self,sql,params=None):
        self.calls.append((sql,params))
        value=(self.control,) if "SELECT payload FROM bob_paper_control" in sql else self.active
        return SimpleNamespace(fetchone=lambda:value)


class DrainTest(unittest.TestCase):
    def test_default_off_and_exact_profile(self):
        with patch.dict(os.environ,{transition.FLAG:"0"}):
            self.assertFalse(transition.no_new_entries(control(),POLICY,NOW))
        with patch.dict(os.environ,{transition.FLAG:"1"}):
            self.assertTrue(transition.no_new_entries(control(),POLICY,NOW))
            self.assertFalse(transition.no_new_entries(control(),{"id":"trend1000dec"},NOW))
            self.assertFalse(transition.no_new_entries(control(),None,NOW))

    def test_invalid_receipt_not_activated(self):
        with patch.dict(os.environ,{transition.FLAG:"1"}):
            for key,value in (("approvedAt",NOW+1),("archiveReceiptSha256","missing"),
                              ("state","retired"),("profile","other")):
                c=control()
                c["researchTransition"][key]=value
                self.assertFalse(transition.no_new_entries(c,POLICY,NOW))

    def test_drain_does_not_enter_or_disable(self):
        conn=Connection()
        with patch.dict(os.environ,{transition.FLAG:"1"}), patch.object(
                paper_simulation.background_push,"degiro_session",return_value="trading"), patch.object(
                paper_simulation.paper_forward_validation,"start"), patch.object(
                paper_simulation,"new_case",side_effect=AssertionError("unexpected entry")):
            paper_simulation.run_once(conn,{}, {}, {}, {},NOW,profile_policy=POLICY)
        self.assertTrue(conn.control["enabled"])
        self.assertNotIn("retiredAt",conn.control)
        self.assertEqual(conn.control["researchTransitionProgress"],"drained-awaiting-retirement")
        self.assertEqual(conn.control["cash"],1000)
        self.assertFalse(any("INSERT" in sql for sql,_ in conn.calls))

    def test_active_case_still_monitored(self):
        conn=Connection(("test",{"product":{"isin":"synthetic"}}))
        with patch.dict(os.environ,{transition.FLAG:"1"}), patch.object(
                paper_simulation.background_push,"degiro_session",return_value="trading"), patch.object(
                paper_simulation.paper_forward_validation,"start"), patch.object(
                paper_simulation,"advance_case",side_effect=RuntimeError("active branch")) as advance:
            with self.assertRaisesRegex(RuntimeError,"active branch"):
                paper_simulation.run_once(conn,{}, {}, {}, {},NOW,profile_policy=POLICY)
        advance.assert_called_once()
        self.assertNotIn("researchTransitionProgress",conn.control)


if __name__=="__main__":
    unittest.main()
