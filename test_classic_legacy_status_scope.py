"""Legacy status is not the current Cloudflare ledger. No network/DB access."""
import unittest
from unittest.mock import patch
import bob_diagnostics
import improvement_status


class LegacyStatusScopeTests(unittest.TestCase):
    def test_owner_pause_not_external_pause(self):
        paper={"state":"paused","pauseReason":"owner-storage-pause",
               "sessionMode":"trading","accountsChecked":8,"accountsTotal":8}
        brief=bob_diagnostics.simulation_runtime_brief({"status":"observed","paper":paper})
        self.assertEqual(brief["paper"]["state"],"paused")
        self.assertEqual(brief["paper"]["pauseReason"],"owner-storage-pause")
        self.assertEqual(brief["heartbeatSource"],"stored-local-postgresql-controls")
        self.assertEqual(brief["externalCampaignStatus"],"not-reported-by-this-local-heartbeat")
        self.assertFalse(brief["freshMarketInputsVerified"])
        with patch.object(improvement_status.background_push,"degiro_session",return_value="trading"):
            card=improvement_status.summarize({},paper,[],1797262701000)["cards"][2]
        self.assertEqual(card["key"],"simulation")
        self.assertEqual(card["state"],"paused")
        self.assertIn("Lokale Render",card["label"])
        self.assertIn("externe Cloudflare-Modellkampagne",card["detail"])

    def test_unknown_pause_not_market_closure(self):
        paper={"state":"paused","accountsChecked":8,"accountsTotal":8}
        brief=bob_diagnostics.simulation_runtime_brief({"status":"observed","paper":paper})
        self.assertNotIn("pauseReason",brief["paper"])
        self.assertNotIn("externalCampaignStatus",brief)
        with patch.object(improvement_status.background_push,"degiro_session",return_value="trading"):
            card=improvement_status.summarize({},paper,[],1797262701000)["cards"][2]
        self.assertIn("Ursache",card["detail"])
        self.assertNotIn("Handelsfensters",card["detail"])


if __name__=="__main__":
    unittest.main()
