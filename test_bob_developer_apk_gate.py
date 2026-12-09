import copy
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch
import xml.etree.ElementTree as ET

from tools.bob_developer_apk_gate import ANDROID, check_manifest, check_signer, verify_apk

PIN = "ab" * 32
XML = '''<manifest xmlns:android="http://schemas.android.com/apk/res/android"
    package="ch.bob.entwickler.stable" android:versionCode="20123" android:versionName="1.0.20123">
    <uses-sdk android:minSdkVersion="26" android:targetSdkVersion="35"/>
    <application android:allowBackup="false" android:usesCleartextTraffic="false">
        <activity android:name="ch.bob.entwickler.MainActivity" android:exported="true">
            <intent-filter>
                <action android:name="android.intent.action.MAIN"/>
                <category android:name="android.intent.category.LAUNCHER"/>
            </intent-filter>
        </activity>
    </application>
</manifest>'''


class ApkGateTests(unittest.TestCase):
    def test_expected_stable_identity_has_no_extra_capabilities(self):
        result = check_manifest(XML, 20123)
        self.assertEqual(result["applicationId"], "ch.bob.entwickler.stable")
        self.assertEqual(result["versionCode"], 20123)
        self.assertEqual(result["permissions"], [])
        self.assertIsNone(result["sharedUserId"])
        self.assertFalse(result["debuggable"])

    def test_wrong_package_version_and_debug_capabilities_fail(self):
        for field, value in (("package", "ch.bob.entwickler"),
                             (ANDROID + "versionCode", "2"),
                             (ANDROID + "sharedUserId", "ch.bob.shared")):
            with self.subTest(field=field), self.assertRaises(ValueError):
                root = ET.fromstring(XML)
                root.set(field, value)
                check_manifest(ET.tostring(root, encoding="unicode"), 20123)
        for name in ("debuggable", "testOnly", "allowBackup", "usesCleartextTraffic"):
            with self.subTest(name=name), self.assertRaises(ValueError):
                root = ET.fromstring(XML)
                root.find("application").set(ANDROID + name, "true")
                check_manifest(ET.tostring(root, encoding="unicode"), 20123)
        for version in (True, 2, 2_100_000_001):
            with self.subTest(version=version), self.assertRaises(ValueError):
                check_manifest(XML, version)

    def test_requested_defined_permissions_instrumentation_and_queries_fail(self):
        for name in ("uses-permission", "uses-permission-sdk-23", "permission", "permission-tree",
                     "permission-group", "instrumentation", "queries"):
            with self.subTest(name=name), self.assertRaises(ValueError):
                root = ET.fromstring(XML)
                ET.SubElement(root, name, {ANDROID + "name": "fixture.capability"})
                check_manifest(ET.tostring(root, encoding="unicode"), 20123)

    def test_extra_components_and_exported_intents_fail(self):
        for name in ("activity", "activity-alias", "service", "receiver", "provider", "uses-library"):
            with self.subTest(name=name), self.assertRaises(ValueError):
                root = ET.fromstring(XML)
                ET.SubElement(root.find("application"), name, {ANDROID + "name": "fixture.component"})
                check_manifest(ET.tostring(root, encoding="unicode"), 20123)
        root = ET.fromstring(XML)
        ET.SubElement(root.find("application/activity/intent-filter"), "data", {ANDROID + "scheme": "bobhandy"})
        with self.assertRaises(ValueError):
            check_manifest(ET.tostring(root, encoding="unicode"), 20123)

    def test_only_one_exact_existing_signer_is_accepted(self):
        signer = "Signer #1 certificate SHA-256 digest: " + PIN + "\n"
        self.assertEqual(check_signer(signer, PIN.upper()), PIN)
        for output, expected in ((signer, "cd" * 32), (signer + signer, PIN),
                                 (signer.replace("#1", "#2"), PIN), (signer, ""), ("", PIN)):
            with self.subTest(output=output, expected=expected), self.assertRaises(ValueError):
                check_signer(output, expected)

    def test_actual_sdk_results_are_required_and_manifest_only_never_proves_signature(self):
        with tempfile.TemporaryDirectory() as temp:
            apk = Path(temp) / "fixture.apk"
            apk.write_bytes(b"fixture")
            responses = [subprocess.CompletedProcess([], 0, XML, ""),
                         subprocess.CompletedProcess([], 0, "Signer #1 certificate SHA-256 digest: " + PIN + "\n", "")]
            with patch("tools.bob_developer_apk_gate.subprocess.run", side_effect=copy.copy(responses)) as run:
                result = verify_apk(apk, 20123, PIN, apkanalyzer="analyzer", apksigner="signer")
                self.assertTrue(result["signatureVerified"])
                self.assertEqual(run.call_args_list[1].args[0][1:4], ["verify", "--verbose", "--print-certs"])
            with patch("tools.bob_developer_apk_gate.subprocess.run", return_value=responses[0]) as run:
                result = verify_apk(apk, 20123, apkanalyzer="analyzer", manifest_only=True)
                self.assertFalse(result["signatureVerified"])
                self.assertEqual(run.call_count, 1)
            with patch("tools.bob_developer_apk_gate.subprocess.run", return_value=subprocess.CompletedProcess([], 1, XML, "")):
                with self.assertRaisesRegex(ValueError, "verification failed"):
                    verify_apk(apk, 20123, PIN, apkanalyzer="analyzer", apksigner="signer")


if __name__ == "__main__":
    unittest.main()
