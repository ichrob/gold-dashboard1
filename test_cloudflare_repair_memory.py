import unittest
from unittest.mock import Mock
from cloudflare_repair_memory import retrieve,MODEL,INDEX,NAMESPACE,DIMENSIONS


class RepairMemoryTests(unittest.TestCase):
    def setUp(self):
        self.embed=Mock(return_value=[1.0]+[0.0]*(DIMENSIONS-1))
        self.query=Mock(return_value=[{"id":"a"*64,"score":0.9,"metadata":{
            "reviewed":True,"synthetic":False,"namespace":NAMESPACE}}])
        self.reserve=Mock(return_value="reserved")
        self.args=dict(embed=self.embed,query=self.query,reserve=self.reserve,
            visible_vectors=2,scope_approved=True,free_plan_verified=True,
            inventory_verified=True,namespace_verified=True)

    def search(self,**kwargs):
        return retrieve("Reviewed timeout diagnosis","test-1",**{**self.args,**kwargs})

    def test_valid_search_is_hint_only(self):
        result=self.search()
        self.assertEqual(result["hints"],[{"recordId":"a"*64,"score":0.9}])
        self.assertFalse(result["automaticRepairPermitted"])
        self.assertFalse(result["authoritative"])
        self.embed.assert_called_once_with(MODEL,"Reviewed timeout diagnosis")
        self.query.assert_called_once_with(INDEX,NAMESPACE,self.embed.return_value,2)
        self.assertEqual(self.reserve.call_args_list[1].kwargs["queried_dimensions"],3072)

    def test_missing_approval_or_index_defers(self):
        for flag in ("scope_approved","free_plan_verified","inventory_verified","namespace_verified"):
            self.assertEqual(self.search(**{flag:False})["status"],"deferred-unverified")
        self.assertEqual(self.search(visible_vectors=0)["status"],"invalid-request")
        self.reserve.assert_not_called()
        self.embed.assert_not_called()
        self.query.assert_not_called()

    def test_no_query_when_invalid_embedding_or_budget(self):
        self.embed.return_value=[float("nan")]*DIMENSIONS
        self.assertEqual(self.search()["status"],"embedding-unverified")
        self.embed.return_value=[1.0]*DIMENSIONS
        self.reserve.side_effect=["reserved","denied"]
        self.assertEqual(self.search()["status"],"query-budget-denied")
        self.query.assert_not_called()

    def test_reject_unreviewed_or_synthetic_matches(self):
        for fields in ({"reviewed":False},{"synthetic":True},{"namespace":"other"}):
            self.query.return_value=[{"id":"a"*64,"score":0.9,"metadata":{
                "reviewed":True,"synthetic":False,"namespace":NAMESPACE,**fields}}]
            result=self.search()
            self.assertEqual(result["status"],"search-unverified")
            self.assertEqual(result["hints"],[])

    def test_provider_failure_no_retry(self):
        self.query.side_effect=RuntimeError("private fixture")
        self.assertEqual(self.search()["status"],"provider-unconfirmed-no-retry")
        self.query.assert_called_once()


if __name__=="__main__":
    unittest.main()
