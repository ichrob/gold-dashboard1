import unittest
from dataclasses import replace
from datetime import datetime,timedelta,timezone
from bob_external_workload_policy import Evidence,ROLES,LOCAL_ONLY,decide


class ExternalWorkloadPolicyTest(unittest.TestCase):
    def setUp(self):
        self.now=datetime(2026,11,28,17,0,tzinfo=timezone.utc)
        self.digest="a"*64
        self.base=Evidence("r2",self.now,True,True,True,True,True,True,True,True)

    def test_all_roles_and_isolated_hyperdrive(self):
        for task,provider in ROLES.items():
            e=replace(self.base,provider=provider)
            caller="cloudflare-worker" if provider=="hyperdrive" else "render"
            result=decide(task,e,self.now,source_digest=self.digest,regenerable=True,caller=caller)
            self.assertEqual(result["destination"],provider)
            self.assertFalse(result["deletionPermitted"])
            self.assertFalse(result["authoritative"])
        e=replace(self.base,provider="hyperdrive")
        self.assertEqual(decide("cloudflare-research-sql-pool",e,self.now,
            source_digest=self.digest,regenerable=True)["reason"],"hyperdrive-worker-only")

    def test_sensitive_tasks_never_offload(self):
        for task in LOCAL_ONLY:
            self.assertEqual(decide(task,self.base,self.now,source_digest=self.digest,
                                    regenerable=True,synthetic=True)["destination"],"render")

    def test_unverified_cost_scope_and_benefit(self):
        for field in ("resource_verified","free_plan_verified","scope_approved","quota_reserved",
                      "original_retained","provider_terms_approved","measured_benefit"):
            e=replace(self.base,**{field:False})
            self.assertEqual(decide("archived-evidence",e,self.now,source_digest=self.digest,
                                   regenerable=True)["destination"],"render")
        e=replace(self.base,measured_benefit=False)
        self.assertEqual(decide("archived-evidence",e,self.now,source_digest=self.digest,
                               synthetic=True)["reason"],"synthetic-pilot-candidate")

    def test_stale_wrong_provider_and_missing_digest(self):
        for e in (replace(self.base,observed_at=self.now-timedelta(minutes=6)),
                  replace(self.base,observed_at=self.now+timedelta(seconds=1)),
                  replace(self.base,provider="d1")):
            self.assertEqual(decide("archived-evidence",e,self.now,source_digest=self.digest,
                                   regenerable=True)["destination"],"render")
        self.assertEqual(decide("archived-evidence",self.base,self.now,regenerable=True)["reason"],
                         "source-digest-missing")

    def test_no_private_origin_no_hyperdrive(self):
        e=replace(self.base,provider="hyperdrive",private_origin_verified=False)
        self.assertEqual(decide("cloudflare-research-sql-pool",e,self.now,source_digest=self.digest,
            regenerable=True,caller="cloudflare-worker")["reason"],"private-origin-unverified")


if __name__=="__main__":
    unittest.main()
