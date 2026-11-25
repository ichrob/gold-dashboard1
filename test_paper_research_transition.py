import os
import unittest
from datetime import datetime
from zoneinfo import ZoneInfo
from types import SimpleNamespace
from unittest.mock import patch
import paper_research_transition as transition
import paper_simulation


PROFILE="normal1000nov"
NOW=int(datetime(2026,11,25,10,0,tzinfo=ZoneInfo('Europe/Zurich')).timestamp()*1000)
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


class CompletedOptimizationTest(unittest.TestCase):
    def fixture(self):
        return dict(portfolio="conservative",status="completed",enabled=True,
                    startAt=NOW-1000000,endAt=NOW-500000,retiredAt=NOW-500000,
                    checkedAt=NOW-400000,cash=80,equity=80,realizedProfit=-20)

    def test_preserves_final_ledger_without_update(self):
        conn=Connection()
        conn.control=self.fixture()
        before=dict(conn.control)
        result=paper_simulation.run_once(conn,{}, {}, {}, {},NOW,
                                          profile_policy={"id":"conservative"})
        self.assertEqual(result,"terminal-preserved")
        self.assertEqual(before,conn.control)
        self.assertEqual(len(conn.calls),2)
        self.assertIn("closed_at IS NULL",conn.calls[1][0])
        self.assertFalse(any("UPDATE " in sql and not sql.endswith("FOR UPDATE") for sql,_ in conn.calls))

    def test_extension_or_pending_case_is_not_terminal(self):
        c=self.fixture()
        p={"id":"conservative"}
        self.assertTrue(transition.completed_candidate(c,p,NOW))
        self.assertFalse(transition.completed_candidate(dict(c,retiredAt=NOW+1),p,NOW))
        self.assertFalse(transition.completed_candidate(dict(c,activeCase="pending"),p,NOW))
        self.assertFalse(transition.completed_candidate(dict(c,checkedAt=NOW+1),p,NOW))
        self.assertFalse(transition.completed_candidate(dict(c,status="running"),p,NOW))
        self.assertFalse(transition.completed_candidate(c,{"id":"normal1000nov"},NOW))
        conn=Connection(("pending",))
        self.assertFalse(transition.no_unsettled_case(conn))

    def test_health_excludes_only_verified_terminal(self):
        import paper_health
        import paper_portfolios
        c=self.fixture()
        class Conn:
            def __init__(self, pending):
                self.pending=pending
            def execute(self,sql,params=None):
                if "closed_at IS NULL" in sql:
                    value=(1,) if self.pending else None
                elif "bob_paper_conservative_control" in sql:
                    value=(c,)
                else:
                    value=({"checkedAt":NOW-1000},)
                return SimpleNamespace(fetchone=lambda:value)
        with patch.object(paper_health.background_push,"degiro_session",return_value="trading"):
            good=paper_health.snapshot(Conn(False),NOW)
            bad=paper_health.snapshot(Conn(True),NOW)
        self.assertEqual(good["accountsCompletedPreserved"],1)
        self.assertEqual(good["accountsTotal"],len(paper_portfolios.POLICIES)-1)
        self.assertEqual(good["state"],"ok")
        self.assertEqual(bad["accountsCompletedPreserved"],0)
        self.assertEqual(bad["state"],"degraded")


if __name__=="__main__":
    unittest.main()
