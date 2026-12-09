"""Production wiring of the shared Cloudflare contract and existing receipt path."""
from pathlib import Path
import unittest

ROOT = Path(__file__).parent
ANDROID = ROOT / "android_companion/app/src/main/java/ch/bob/degirocompanion"


class OwnerCloudflareConfigWiringTests(unittest.TestCase):
    def test_one_shared_fixture_is_a_build_input_and_existing_workflow_trigger(self):
        fixture = "testdata/owner_cloudflare_config_v1.json"
        self.assertTrue((ROOT / fixture).is_file())
        gradle = (ROOT / "android_companion/app/build.gradle.kts").read_text()
        self.assertIn(f'it.inputs.file(rootProject.projectDir.parentFile.resolve("{fixture}"))', gradle)
        workflow = (ROOT / ".github/workflows/android-companion.yml").read_text()
        self.assertIn(f'      - "{fixture}"', workflow)

    def test_metadata_uses_existing_ack_lock_editor_and_display_only_cache_read(self):
        source = (ANDROID / "PhoneDiagnostics.kt").read_text()
        getter = source.split("fun ownerCloudflareConfig(", 1)[1].split("private fun key(", 1)[0]
        for forbidden in (".edit(", "queue(", "URL(", "sendDevice("):
            self.assertNotIn(forbidden, getter)
        ack = source.split('check(answer.opt("ok")==true', 1)[1]
        self.assertLess(ack.index("synchronized(lock)"), ack.index("OwnerCloudflareConfig.acknowledge("))
        self.assertIn('samePairing,sent.getString("reportId"),currentId', ack)
        self.assertIn('answer.opt("reportId"),answer.opt("ok"),answer.opt("saved")', ack)
        self.assertIn('edit.putString(OWNER_CLOUDFLARE_CONFIG,OwnerCloudflareConfig.store(config))', ack)
        self.assertLess(ack.index("OwnerCloudflareConfig.acknowledge("), ack.index("edit.commit()"))
        activity = (ANDROID / "WorkflowActivity.kt").read_text()
        self.assertIn('OwnerCloudflareRuleCatalog.rules(PhoneDiagnostics.ownerCloudflareConfig(this))', activity)
        self.assertIn('val report = OwnerRuleCatalog.report(rules)', activity)


if __name__ == "__main__":
    unittest.main()
