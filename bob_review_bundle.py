"""Build a bounded offline review bundle from exact local Git objects.

Never checks out, imports, executes or uploads PR code. The input PR snapshot
must be collected separately from GitHub. This is review material, not proof
of the snapshot's authenticity, CI, reviewer identity or semantic approval.
"""
import argparse
import json
import os
from pathlib import Path
import re
import subprocess
import sys

from review_coverage import _PATH, _PRIVATE, _SHA, _counts, digest, plan
from review_receipts import manifest

MAX_BLOB = 200_000
MAX_CONTEXT = 2_000_000
MAX_SNAPSHOT = 1_000_000
REGULAR_MODES = {"100644", "100755"}
RAW_ENTRY = re.compile(r":(\d{6}) (\d{6}) ([0-9a-f]{40}) ([0-9a-f]{40}) ([AMD])")


def _git(repository, *args):
    # Do not run hooks, filters, text converters, diff commands or PR programs.
    # Replacement objects must not change the content of an already bound SHA.
    result = subprocess.run(
        ["git", "--no-replace-objects", "-C", str(repository), *args],
        stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=15, check=False)
    if result.returncode:
        raise ValueError("local-git-object-unavailable")
    return result.stdout


def _text(raw):
    try:
        result = raw.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise ValueError("unsupported-text-encoding") from exc
    if "\0" in result:
        raise ValueError("unsupported-binary-content")
    return result


def _blob(repository, mode, oid):
    if mode == "000000" and oid == "0" * 40:
        return None
    if mode not in REGULAR_MODES or oid == "0" * 40:
        raise ValueError("unsupported-file-mode")
    size = int(_git(repository, "cat-file", "-s", oid))
    if not 0 <= size <= MAX_BLOB:
        raise ValueError("full-file-context-budget-exhausted")
    raw = _git(repository, "cat-file", "blob", oid)
    if len(raw) != size:
        raise ValueError("git-blob-size-mismatch")
    text = _text(raw)
    if _PRIVATE.search(text):
        raise ValueError("private-full-file-context")
    return {"mode": mode, "blob": oid, "bytes": size,
            "sha256": digest(text), "text": text}


def build_bundle(pr, repository, *, chunk_limit=4000, max_chunks=32):
    """Bind all changed paths, modes, whole files and patch parts to one tree pair.

    The exact local Git inventory is authoritative for bundle contents. The
    independently obtained PR snapshot must agree with its revisions and line
    counts. Uncommitted working-tree files are deliberately never consulted.
    """
    head, base = pr["head"]["sha"], pr["base"]["sha"]
    if not all(isinstance(x, str) and _SHA.fullmatch(x) for x in (head, base)):
        raise ValueError("invalid-revision")
    if not 1 <= pr["changed_files"] <= 50:
        raise ValueError("incomplete-inventory-or-budget")
    for revision in (head, base):
        if _git(repository, "cat-file", "-t", revision).strip() != b"commit":
            raise ValueError("revision-is-not-a-commit")
    if _git(repository, "merge-base", base, head).decode().strip() != base:
        raise ValueError("base-not-integrated")
    entries = _git(repository, "diff-tree", "--no-commit-id", "--raw", "-r",
                   "--no-renames", "-z", base, head).split(b"\0")
    if entries[-1] != b"" or (len(entries) - 1) % 2:
        raise ValueError("invalid-git-inventory")
    entries.pop()
    if len(entries) // 2 != pr["changed_files"]:
        raise ValueError("incomplete-git-inventory")
    files, context, total_bytes = [], [], 0
    for metadata, raw_path in zip(entries[::2], entries[1::2]):
        entry = RAW_ENTRY.fullmatch(_text(metadata))
        path = _text(raw_path)
        if (entry is None or not _PATH.fullmatch(path) or path.startswith("/") or
                any(part in ("", ".", "..") for part in path.split("/"))):
            raise ValueError("unsupported-git-entry")
        old_mode, new_mode, old_blob, new_blob, status = entry.groups()
        before, after = (_blob(repository, old_mode, old_blob),
                         _blob(repository, new_mode, new_blob))
        total_bytes += sum(item["bytes"] for item in (before, after) if item)
        if total_bytes > MAX_CONTEXT:
            raise ValueError("full-file-context-budget-exhausted")
        patch_with_headers = _text(_git(
            repository, "diff", "--no-ext-diff", "--no-textconv", "--no-color",
            "--no-renames", "--unified=3", base, head, "--", path))
        start = re.search(r"^@@ ", patch_with_headers, re.M)
        if start is None:
            raise ValueError("unsupported-nontextual-change")
        patch = patch_with_headers[start.start():]
        additions, deletions = _counts(patch)
        files.append({"filename": path, "status": {"A": "added", "M": "modified", "D": "removed"}[status],
                      "patch": patch, "additions": additions, "deletions": deletions})
        context.append({"path": path, "status": status, "before": before, "after": after})
    coverage = plan(pr, files, head, base, chunk_limit=chunk_limit, max_chunks=max_chunks)
    patch_manifest = manifest(coverage)
    full_context = {
        "head": head, "base": base,
        "head_tree": _git(repository, "rev-parse", head + "^{tree}").decode().strip(),
        "base_tree": _git(repository, "rev-parse", base + "^{tree}").decode().strip(),
        "patch_manifest_sha256": patch_manifest["manifest_sha256"],
        "files": sorted(context, key=lambda item: item["path"]),
    }
    body = {"schema": 1, "scope": "local-git-patches-and-full-changed-files",
            "coverage": coverage, "patch_manifest": patch_manifest,
            "context": full_context, "context_bytes": total_bytes,
            "snapshot_authenticated": False, "ci_checked": False,
            "reviewer_identity_verified": False, "approval": False,
            "whole_change_review_required": True}
    encoded = json.dumps(body, sort_keys=True, separators=(",", ":"), ensure_ascii=True)
    return {**body, "bundle_sha256": digest(encoded)}


def main(argv=None):
    parser = argparse.ArgumentParser(description="Bob: vollständiges lokales Prüfpaket erstellen, ohne Freigabe.")
    parser.add_argument("--pr-json", required=True, type=Path,
                        help="Unveränderte GitHub-REST-Antwort zu einem offenen, prüfbereiten PR")
    parser.add_argument("--repository", type=Path, default=Path("."), help="Vorhandener lokaler Git-Klon")
    parser.add_argument("--output", required=True, type=Path, help="Neue lokale JSON-Datei; wird niemals überschrieben")
    args = parser.parse_args(argv)
    try:
        with args.pr_json.open("rb") as source:
            raw = source.read(MAX_SNAPSHOT + 1)
        if len(raw) > MAX_SNAPSHOT:
            raise ValueError("pr-snapshot-too-large")
        bundle = build_bundle(json.loads(raw), args.repository)
        output = (json.dumps(bundle, ensure_ascii=False, indent=2) + "\n").encode("utf-8")
        fd = os.open(args.output, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(fd, "wb") as target:
            target.write(output)
        print(json.dumps({"file": str(args.output), "files": bundle["coverage"]["files"],
                          "parts": len(bundle["coverage"]["parts"]),
                          "bundle_sha256": bundle["bundle_sha256"], "approval": False}))
        return 0
    except ValueError as exc:
        print("Prüfpaket nicht erstellt: " + str(exc), file=sys.stderr)
    except (OSError, KeyError, TypeError, subprocess.TimeoutExpired):
        print("Prüfpaket nicht erstellt: Eingabe, Git-Objekte oder neue Ausgabedatei fehlen.", file=sys.stderr)
    return 1


if __name__ == "__main__":
    sys.exit(main())
