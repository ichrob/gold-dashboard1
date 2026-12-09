"""Package only committed public console files with exact source provenance."""
import argparse
import hashlib
import json
from pathlib import Path
import re
import shutil
import subprocess
import zipfile


CONSOLE_FILES = (
    "bob-entwickler/app.py", "bob-entwickler/goals.py",
    "bob-entwickler/drafts.py", "bob-entwickler/publish.py",
    "bob-entwickler/README.md",
)
ASSETS = ("Bob-Entwickler-KI-Zentrale.zip", "Bob-Entwickler-debug.apk")


def check_source(repository, revision):
    if re.fullmatch(r"[a-f0-9]{40}", revision or "") is None:
        raise ValueError("An exact source commit is required")
    head = subprocess.check_output(
        ["git", "-C", str(repository), "rev-parse", "HEAD"], text=True).strip()
    if head != revision:
        raise ValueError("Checkout does not match the release source")


def check_archive(repository, archive, revision):
    with zipfile.ZipFile(archive) as bundle:
        actual = [name for name in bundle.namelist() if not name.endswith("/")]
        if len(actual) != len(CONSOLE_FILES) or set(actual) != set(CONSOLE_FILES):
            raise ValueError("Unexpected console archive contents")
        if sum(item.file_size for item in bundle.infolist()) > 4_000_000:
            raise ValueError("Console archive exceeds the unpacked limit")
        for name in CONSOLE_FILES:
            expected = subprocess.check_output(
                ["git", "-C", str(repository), "show", revision + ":" + name])
            if bundle.read(name) != expected:
                raise ValueError("Archive does not match the committed source")


def verify(repository, output, revision):
    """Verify downloaded assets, not a newly rebuilt debug APK."""
    repository, output = map(Path, (repository, output))
    check_source(repository, revision)
    limits = {ASSETS[0]: 4_000_000, ASSETS[1]: 64_000_000,
              "BUILD.json": 65536, "SHA256SUMS.txt": 2048}
    for name, limit in limits.items():
        path = output / name
        if not path.is_file() or not 0 < path.stat().st_size <= limit:
            raise ValueError("Missing or oversized release asset")
    manifest = json.loads((output / "BUILD.json").read_text(encoding="utf-8"))
    if (not isinstance(manifest, dict) or manifest.get("sourceSha") != revision
            or manifest.get("kind") != "bob-developer-debug-bundle"
            or manifest.get("deviceVerified") is not False
            or not isinstance(manifest.get("files"), dict)
            or set(manifest["files"]) != set(ASSETS)):
        raise ValueError("Release provenance does not match")
    digests = {}
    for name in (*ASSETS, "BUILD.json"):
        data = (output / name).read_bytes()
        digests[name] = hashlib.sha256(data).hexdigest()
        if name in ASSETS and manifest["files"][name] != {
                "sha256": digests[name], "bytes": len(data)}:
            raise ValueError("Release asset differs from its manifest")
    lines = (output / "SHA256SUMS.txt").read_text(encoding="ascii").splitlines()
    expected = {f"{digest}  {name}" for name, digest in digests.items()}
    if len(lines) != len(expected) or set(lines) != expected:
        raise ValueError("Release checksum list does not match")
    check_archive(repository, output / ASSETS[0], revision)


def package(repository, output, apk, revision):
    repository, output, apk = map(Path, (repository, output, apk))
    check_source(repository, revision)
    if not apk.is_file() or apk.stat().st_size == 0:
        raise ValueError("A separately signature-verified APK is required")
    if output.is_symlink() or (output.exists() and
            (not output.is_dir() or any(output.iterdir()))):
        raise ValueError("The release output directory must be new or empty")
    output.mkdir(parents=True, exist_ok=True)
    archive = output / ASSETS[0]
    subprocess.run(["git", "-C", str(repository), "archive", "--format=zip",
                    "--output=" + str(archive.resolve()), revision,
                    *CONSOLE_FILES], check=True)
    check_archive(repository, archive, revision)
    staged_apk = output / ASSETS[1]
    shutil.copyfile(apk, staged_apk)
    files = {}
    for path in (archive, staged_apk):
        files[path.name] = {"sha256": hashlib.sha256(path.read_bytes()).hexdigest(),
                            "bytes": path.stat().st_size}
    manifest = output / "BUILD.json"
    manifest.write_text(json.dumps({"sourceSha": revision,
        "kind": "bob-developer-debug-bundle", "deviceVerified": False,
        "files": files}, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    checksums = [f"{data['sha256']}  {name}\n" for name, data in files.items()]
    checksums.append(hashlib.sha256(manifest.read_bytes()).hexdigest() + "  BUILD.json\n")
    (output / "SHA256SUMS.txt").write_text("".join(checksums), encoding="ascii")
    verify(repository, output, revision)
    return files


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repository", default=".")
    parser.add_argument("--output", required=True)
    parser.add_argument("--apk")
    parser.add_argument("--verify", action="store_true")
    parser.add_argument("--revision", required=True)
    args = parser.parse_args()
    if args.verify:
        verify(args.repository, args.output, args.revision)
    elif args.apk:
        package(args.repository, args.output, args.apk, args.revision)
    else:
        parser.error("--apk is required when building a bundle")


if __name__ == "__main__":
    main()
