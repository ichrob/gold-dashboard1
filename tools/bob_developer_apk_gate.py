"""Check the compiled developer APK without reading signing secrets."""
import argparse
import json
from pathlib import Path
import re
import subprocess
import xml.etree.ElementTree as ET

ANDROID = "{http://schemas.android.com/apk/res/android}"
PACKAGE = "ch.bob.entwickler.stable"
ACTIVITY = "ch.bob.entwickler.MainActivity"


def certificate_pin(value):
    normalized = re.sub(r"[:\s]", "", value or "").lower()
    if not re.fullmatch(r"[a-f0-9]{64}", normalized):
        raise ValueError("A valid public signing certificate pin is required")
    return normalized


def check_manifest(xml, version_code):
    if type(version_code) is not int or not 3 <= version_code <= 2_100_000_000:
        raise ValueError("A stable developer version above the old debug version is required")
    if not isinstance(xml, str) or len(xml) > 1_000_000 or "<!DOCTYPE" in xml or "<!ENTITY" in xml:
        raise ValueError("Unexpected compiled manifest format")
    root = ET.fromstring(xml)
    if (root.tag != "manifest" or root.get("package") != PACKAGE or
            root.get(ANDROID + "versionCode") != str(version_code)):
        raise ValueError("Compiled package or version differs from the release target")
    if any(name in root.attrib for name in (
            ANDROID + "sharedUserId", ANDROID + "sharedUserLabel", ANDROID + "sharedUserMaxSdkVersion")):
        raise ValueError("Shared Android identities are forbidden")
    # This app deliberately needs no Android permissions, instrumentation,
    # visibility queries, services, receivers, providers or shared libraries.
    if any(child.tag not in ("uses-sdk", "application") for child in root):
        raise ValueError("Unexpected permission or top-level manifest component")
    applications = root.findall("application")
    if len(applications) != 1:
        raise ValueError("Exactly one application is required")
    app = applications[0]
    if (app.get(ANDROID + "debuggable", "false") != "false" or
            app.get(ANDROID + "testOnly", "false") != "false" or
            app.get(ANDROID + "allowBackup") != "false" or
            app.get(ANDROID + "usesCleartextTraffic") != "false"):
        raise ValueError("Debug, test-only, backup or cleartext capability is forbidden")
    if any(name in app.attrib for name in (
            ANDROID + "process", ANDROID + "permission", ANDROID + "backupAgent",
            ANDROID + "zygotePreloadName", ANDROID + "appComponentFactory")):
        raise ValueError("Unexpected application capability")
    if len(app) != 1 or app[0].tag != "activity":
        raise ValueError("Only the developer launcher activity is allowed")
    activity = app[0]
    if (activity.get(ANDROID + "name") != ACTIVITY or
            activity.get(ANDROID + "exported") != "true" or
            any(ANDROID + name in activity.attrib for name in ("permission", "process", "parentActivityName"))):
        raise ValueError("Unexpected developer activity")
    if len(activity) != 1 or activity[0].tag != "intent-filter":
        raise ValueError("Only one launcher intent filter is allowed")
    intents = activity[0]
    expected = {("action", "android.intent.action.MAIN"),
                ("category", "android.intent.category.LAUNCHER")}
    if (len(intents) != 2 or {(item.tag, item.get(ANDROID + "name")) for item in intents} != expected
            or any(len(item) or set(item.attrib) != {ANDROID + "name"} for item in intents)):
        raise ValueError("Unexpected exported developer intent")
    return {"applicationId": PACKAGE, "versionCode": version_code,
            "debuggable": False, "permissions": [], "sharedUserId": None,
            "instrumentation": [], "exportedComponents": [ACTIVITY]}


def check_signer(output, expected_cert):
    expected = certificate_pin(expected_cert)
    signers = re.findall(r"^Signer #(\d+) certificate SHA-256 digest: ([0-9a-fA-F: ]+)$", output, re.M)
    if len(signers) != 1 or signers[0][0] != "1" or certificate_pin(signers[0][1]) != expected:
        raise ValueError("APK signing certificate differs from the existing pinned identity")
    return expected


def _run(command):
    # Only SDK readers; never invoke a signing command or accept key material.
    result = subprocess.run([str(x) for x in command], capture_output=True,
                            text=True, timeout=60, check=False)
    if result.returncode != 0:
        raise ValueError("Android SDK verification failed")
    return result.stdout


def verify_apk(apk, version_code, expected_cert=None, *, apkanalyzer, apksigner=None, manifest_only=False):
    if not apkanalyzer or (not manifest_only and not apksigner):
        raise ValueError("Android SDK verification tools are required")
    if not manifest_only:
        certificate_pin(expected_cert)
    apk = Path(apk)
    if apk.is_symlink() or not apk.is_file() or not 0 < apk.stat().st_size <= 64_000_000:
        raise ValueError("Missing or oversized developer APK")
    checked = check_manifest(_run([apkanalyzer, "manifest", "print", apk]), version_code)
    if manifest_only:
        return {**checked, "signatureVerified": False}
    if not apksigner:
        raise ValueError("Signature verification tool is required")
    # apksigner's successful exit validates the APK; its certificate output then
    # binds that exact verified signature to the owner's existing public pin.
    signer = _run([apksigner, "verify", "--verbose", "--print-certs", apk])
    return {**checked, "certificateSha256": check_signer(signer, expected_cert), "signatureVerified": True}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--apk", required=True)
    parser.add_argument("--version-code", required=True, type=int)
    parser.add_argument("--apkanalyzer", required=True)
    parser.add_argument("--apksigner")
    parser.add_argument("--certificate-sha256")
    parser.add_argument("--manifest-only", action="store_true",
                        help="PR-only check of an unsigned release; never proves a signature")
    args = parser.parse_args()
    result = verify_apk(args.apk, args.version_code, args.certificate_sha256,
                        apkanalyzer=args.apkanalyzer, apksigner=args.apksigner,
                        manifest_only=args.manifest_only)
    print(json.dumps(result, sort_keys=True))


if __name__ == "__main__":
    main()
