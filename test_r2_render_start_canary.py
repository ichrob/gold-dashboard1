import unittest
from unittest.mock import Mock
from r2_render_start_canary import run_start_canary
from r2_render_bridge_probe import PROBE


class RenderStartCanaryTest(unittest.TestCase):
    def setUp(self):
        self.now=1795881600
        self.env={"BOB_R2_CANARY_ON_START":"1","BOB_R2_CANARY_COST_APPROVED":"1",
                  "BOB_R2_CANARY_EXPIRES_UNIX":str(self.now+300),
                  "BOB_R2_CANARY_ORIGIN":"https://bob-render-archive-canary.fixture.workers.dev",
                  "BOB_R2_CANARY_KEY_HEX":"a"*64}
        self.claim=Mock(return_value=True)
        self.send=Mock(return_value="synthetic-probe-confirmed")

    def run_probe(self):
        return run_start_canary(self.claim,environ=self.env,now=self.now,send=self.send)

    def test_single_claim_before_network(self):
        self.claim.side_effect=[True,False]
        self.assertEqual(self.run_probe(),"synthetic-probe-confirmed")
        self.assertEqual(self.run_probe(),"already-claimed-or-unverified")
        self.claim.assert_called_with(PROBE)
        self.send.assert_called_once_with(self.env["BOB_R2_CANARY_ORIGIN"],bytes.fromhex("a"*64),
                                          verified_origin=self.env["BOB_R2_CANARY_ORIGIN"],enabled=True)

    def test_missing_or_invalid_configuration_prevents_claim(self):
        initial=dict(self.env)
        for key,value in (("BOB_R2_CANARY_ON_START","0"),("BOB_R2_CANARY_COST_APPROVED","0"),
                          ("BOB_R2_CANARY_EXPIRES_UNIX",str(self.now)),
                          ("BOB_R2_CANARY_EXPIRES_UNIX",str(self.now+901)),
                          ("BOB_R2_CANARY_ORIGIN","https://other.workers.dev"),
                          ("BOB_R2_CANARY_KEY_HEX","")):
            self.env=dict(initial)
            self.env[key]=value
            self.assertNotEqual(self.run_probe(),"synthetic-probe-confirmed")
        self.claim.assert_not_called()
        self.send.assert_not_called()

    def test_failed_claim_and_failed_request_are_redacted(self):
        self.claim.side_effect=RuntimeError("private-test-error")
        self.assertEqual(self.run_probe(),"claim-unverified")
        self.send.assert_not_called()
        self.claim.side_effect=[True,False]
        self.send.side_effect=RuntimeError("private-test-error")
        self.assertEqual(self.run_probe(),"probe-unconfirmed-no-retry")
        self.assertEqual(self.run_probe(),"already-claimed-or-unverified")
        self.send.assert_called_once()


if __name__=="__main__":
    unittest.main()
