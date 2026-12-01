import unittest
from datetime import datetime,timedelta,timezone
from cloudflare_repair_projection import project,PROCEDURES


class RepairProjectionTests(unittest.TestCase):
    def setUp(self):
        self.now=datetime(2026,11,28,19,0,tzinfo=timezone.utc)
        self.code="cloudflare-worker-error"
        self.procedure="worker-runtime-v1"
        self.evidence={"code":self.code,"procedure_id":self.procedure,
            "source_digest":"a"*64,"observed_at":self.now,
            "runtime_recovery_verified":True,"procedure_reviewed":True,
            "raw_log":"private-example-do-not-export",
            "issue_body":"arbitrary text"}

    def projection(self,**kwargs):
        return project(self.code,self.procedure,**{"evidence":self.evidence,"now":self.now,
            "scope_approved":True,**kwargs})

    def test_only_fixed_reviewed_summary(self):
        result=self.projection()
        self.assertIsNotNone(result)
        self.assertEqual(result["embeddingText"],PROCEDURES[self.code][1])
        self.assertFalse(result["automaticRepairPermitted"])
        self.assertFalse(result["deletionPermitted"])
        self.assertNotIn("private-example",str(result))
        self.assertNotIn("arbitrary text",str(result))
        self.assertNotIn(self.evidence["source_digest"],str(result))
        self.assertEqual(result["record"][1],"repair-summary")

    def test_same_procedure_deduplicates_incidents(self):
        original=self.projection()
        updated=self.projection(evidence={**self.evidence,"source_digest":"b"*64,
                                           "observed_at":self.now-timedelta(hours=1)})
        self.assertEqual(original["record"],updated["record"])

    def test_ci_status_is_not_runtime_proof(self):
        for key in ("runtime_recovery_verified","procedure_reviewed"):
            self.assertIsNone(self.projection(evidence={**self.evidence,key:False,
                "ci_passed":True,"issue_closed":True}))
        self.assertIsNone(self.projection(scope_approved=False))

    def test_invalid_evidence(self):
        for changes in ({"code":"push-unhealthy"},{"procedure_id":"other"},
                        {"source_digest":"bad"},{"observed_at":self.now+timedelta(seconds=1)},
                        {"observed_at":self.now-timedelta(days=8)},
                        {"observed_at":self.now.replace(tzinfo=None)}):
            self.assertIsNone(self.projection(evidence={**self.evidence,**changes}))
        self.assertIsNone(project("unknown",self.procedure,evidence=self.evidence,
                                  now=self.now,scope_approved=True))

if __name__=="__main__":
    unittest.main()
