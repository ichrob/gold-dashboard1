"""Package only committed public console files with exact source provenance."""
import argparse
import hashlib
import json
from pathlib import Path
import re
import shutil
import subprocess
import zipfile

from tools.bob_developer_apk_gate import verify_apk


CONSOLE_FILES = (
    "bob-entwickler/app.py", "bob-entwickler/activity.py", "bob-entwickler/goals.py",
    "bob-entwickler/drafts.py", "bob-entwickler/publish.py",
    "bob-entwickler/README.md",
)
ASSETS = ("Bob-Entwickler-KI-Zentrale.zip", "Bob-Entwickler-debug.apk")
VARIANTS = {
    "debug": (ASSETS, "bob-developer-debug-bundle"),
    "stable": ((ASSETS[0], "Bob-Entwickler.apk"), "bob-developer-stable-bundle"),
}


def variant_details(variant):
    if variant not in VARIANTS:
        raise ValueError("Unknown developer release variant")
    return VARIANTS[variant]


def check_source(repository, revision):
    if re.fullmatch(r"[a-f0-9]{40}", revision or "") is None:
        raise ValueError("An exact source commit is required")
    head = subprocess.check_output(
        ["git", "--no-replace-objects", "-C", str(repository), "rev-parse", "HEAD"], text=True).strip()
    if head != revision:
        raise ValueError("Checkout does not match the release source")


def check_archive(repository, archive, revision):
    # Old immutable releases predate the local journal. Decide their exact
    # allowlist from their Git source, never from ZIP contents or working files.
    activity = "bob-entwickler/activity.py"
    committed_activity = subprocess.check_output(
        ["git", "--no-replace-objects", "-C", str(repository), "ls-tree", "-z",
         "--name-only", revision, "--", activity])
    files = CONSOLE_FILES if committed_activity else tuple(
        name for name in CONSOLE_FILES if name != activity)
    with zipfile.ZipFile(archive) as bundle:
        actual = [name for name in bundle.namelist() if not name.endswith("/")]
        if len(actual) != len(files) or set(actual) != set(files):
            raise ValueError("Unexpected console archive contents")
        if sum(item.file_size for item in bundle.infolist()) > 4_000_000:
            raise ValueError("Console archive exceeds the unpacked limit")
        for name in files:
            expected = subprocess.check_output(
                ["git", "--no-replace-objects", "-C", str(repository), "show", revision + ":" + name])
            if bundle.read(name) != expected:
                raise ValueError("Archive does not match the committed source")


def verify(repository, output, revision, *, variant="debug", version_code=None,
           certificate_sha256=None, apkanalyzer=None, apksigner=None):
    """Verify downloaded bytes and, for stable releases, their actual Android identity."""
    repository, output = map(Path, (repository, output))
    assets, kind = variant_details(variant)
    check_source(repository, revision)
    limits = {assets[0]: 4_000_000, assets[1]: 64_000_000,
              "BUILD.json": 65536, "SHA256SUMS.txt": 2048}
    for name, limit in limits.items():
        path = output / name
        if path.is_symlink() or not path.is_file() or not 0 < path.stat().st_size <= limit:
            raise ValueError("Missing or oversized release asset")
    manifest = json.loads((output / "BUILD.json").read_text(encoding="utf-8"))
    if (not isinstance(manifest, dict) or manifest.get("sourceSha") != revision
            or manifest.get("kind") != kind
            or manifest.get("deviceVerified") is not False
            or not isinstance(manifest.get("files"), dict)
            or set(manifest["files"]) != set(assets)):
        raise ValueError("Release provenance does not match")
    digests = {}
    for name in (*assets, "BUILD.json"):
        data = (output / name).read_bytes()
        digests[name] = hashlib.sha256(data).hexdigest()
        if name in assets and manifest["files"][name] != {
                "sha256": digests[name], "bytes": len(data)}:
            raise ValueError("Release asset differs from its manifest")
    lines = (output / "SHA256SUMS.txt").read_text(encoding="ascii").splitlines()
    expected = {f"{digest}  {name}" for name, digest in digests.items()}
    if len(lines) != len(expected) or set(lines) != expected:
        raise ValueError("Release checksum list does not match")
    check_archive(repository, output / assets[0], revision)
    if variant == "stable":
        checked = verify_apk(output / assets[1], version_code, certificate_sha256,
                             apkanalyzer=apkanalyzer, apksigner=apksigner)
        if manifest.get("android") != checked:
            raise ValueError("Published Android identity differs from the verified APK")


def package(repository, output, apk, revision, *, variant="debug", version_code=None,
            certificate_sha256=None, apkanalyzer=None, apksigner=None):
    repository, output, apk = map(Path, (repository, output, apk))
    assets, kind = variant_details(variant)
    check_source(repository, revision)
    if not apk.is_file() or apk.stat().st_size == 0:
        raise ValueError("A separately signature-verified APK is required")
    if output.is_symlink() or (output.exists() and
            (not output.is_dir() or any(output.iterdir()))):
        raise ValueError("The release output directory must be new or empty")
    options = {"variant": variant, "version_code": version_code,
               "certificate_sha256": certificate_sha256,
               "apkanalyzer": apkanalyzer, "apksigner": apksigner}
    android = None
    if variant == "stable":
        android = verify_apk(apk, version_code, certificate_sha256,
                             apkanalyzer=apkanalyzer, apksigner=apksigner)
    output.mkdir(parents=True, exist_ok=True)
    archive = output / assets[0]
    subprocess.run(["git", "--no-replace-objects", "-C", str(repository), "archive", "--format=zip",
                    "--output=" + str(archive.resolve()), revision,
                    *CONSOLE_FILES], check=True)
    check_archive(repository, archive, revision)
    staged_apk = output / assets[1]
    shutil.copyfile(apk, staged_apk)
    files = {}
    for path in (archive, staged_apk):
        files[path.name] = {"sha256": hashlib.sha256(path.read_bytes()).hexdigest(),
                            "bytes": path.stat().st_size}
    manifest = output / "BUILD.json"
    metadata = {"sourceSha": revision, "kind": kind, "deviceVerified": False, "files": files}
    if android is not None:
        metadata["android"] = android
    manifest.write_text(json.dumps(metadata, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    checksums = [f"{data['sha256']}  {name}\n" for name, data in files.items()]
    checksums.append(hashlib.sha256(manifest.read_bytes()).hexdigest() + "  BUILD.json\n")
    (output / "SHA256SUMS.txt").write_text("".join(checksums), encoding="ascii")
    verify(repository, output, revision, **options)
    return files


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repository", default=".")
    parser.add_argument("--output", required=True)
    parser.add_argument("--apk")
    parser.add_argument("--verify", action="store_true")
    parser.add_argument("--revision", required=True)
    parser.add_argument("--variant", choices=tuple(VARIANTS), default="debug")
    parser.add_argument("--version-code", type=int)
    parser.add_argument("--certificate-sha256")
    parser.add_argument("--apkanalyzer")
    parser.add_argument("--apksigner")
    args = parser.parse_args()
    if args.variant == "stable" and not all((args.version_code, args.certificate_sha256,
                                              args.apkanalyzer, args.apksigner)):
        parser.error("Stable bundles require the expected version, public certificate pin and SDK verification tools")
    options = {"variant": args.variant, "version_code": args.version_code,
               "certificate_sha256": args.certificate_sha256,
               "apkanalyzer": args.apkanalyzer, "apksigner": args.apksigner}
    if args.verify:
        verify(args.repository, args.output, args.revision, **options)
    elif args.apk:
        package(args.repository, args.output, args.apk, args.revision, **options)
    else:
        parser.error("--apk is required when building a bundle")


if __name__ == "__main__":
    main()
