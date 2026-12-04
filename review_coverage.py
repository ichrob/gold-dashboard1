"""Offline, fail-closed text-patch coverage plan; never grants approvals."""
import hashlib
import re

_SHA = re.compile(r"[0-9a-f]{40}")
_PATH = re.compile(r"[A-Za-z0-9_.\-/]{1,180}")
_SUFFIX = (".py", ".js", ".cjs", ".html", ".yml", ".yaml", ".md", ".kt", ".kts")
_PRIVATE = re.compile(r"-----BEGIN |api[_-]?key|access[_-]?token|authorization\s*[:=]|bearer\s+|password\s*[:=]|passwort\s*[:=]|secret\s*[:=]|private[_-]?key|\biban\b|https?://[^/\s]+@", re.I)
_HUNK = re.compile(r"@@ -\d+(?:,(\d+))? \+\d+(?:,(\d+))? @@(?: .*)?")
_REPO = "ichrob/gold-dashboard1"


def digest(s):
    return hashlib.sha256(s.encode("utf-8")).hexdigest()


def _counts(patch):
    """Check each unified hunk and count changed lines; reject omissions."""
    remaining = None
    added = deleted = 0
    previous_line = False
    for line in patch.splitlines():
        h = _HUNK.fullmatch(line)
        if h:
            if remaining not in (None, [0, 0]):
                raise ValueError("incomplete-hunk")
            remaining = [int(v) if v is not None else 1 for v in h.groups()]
            previous_line = False
            continue
        if line == r"\ No newline at end of file" and previous_line:
            previous_line = False
            continue
        if remaining is None or not line or line[0] not in " +-":
            raise ValueError("unsupported-patch")
        kind = line[0]
        remaining[0] -= kind != "+"
        remaining[1] -= kind != "-"
        if min(remaining) < 0:
            raise ValueError("incomplete-hunk")
        added += kind == "+"
        deleted += kind == "-"
        previous_line = True
    if remaining != [0, 0] or not (added or deleted):
        raise ValueError("incomplete-hunk")
    return added, deleted


def plan(pr, files, head, base, *, chunk_limit=4000, max_chunks=32):
    """Use exact current PR metadata and the complete file inventory.

    Covers textual patch bytes only, not semantic correctness, mode changes,
    full-file context or CI. Split parts require separate cross-file review.
    No provider call, secret access or GitHub mutation occurs here.
    """
    if not all(isinstance(x, str) and _SHA.fullmatch(x) for x in (head, base)):
        raise ValueError("invalid-revision")
    if (pr["state"] != "open" or pr.get("draft") or
            pr["head"]["sha"] != head or pr["base"]["sha"] != base or
            pr["base"]["ref"] != "main" or any(pr[x]["repo"]["full_name"] != _REPO for x in ("head", "base"))):
        raise ValueError("stale-or-untrusted-pr")
    if not (1 <= len(files) == pr["changed_files"] <= 50 and 1 <= max_chunks <= 32 and 1 <= chunk_limit <= 4000):
        raise ValueError("incomplete-inventory-or-budget")
    seen, batches = set(), []
    totals = [0, 0]
    for f in sorted(files, key=lambda f: f["filename"]):
        path, patch = f["filename"], f.get("patch")
        if (not _PATH.fullmatch(path) or path.startswith(("/", "vendor/", "node_modules/", ".github/ISSUE_TEMPLATE/")) or
                any(x in ("", ".", "..") for x in path.split("/")) or not path.endswith(_SUFFIX) or
                path in seen or f["status"] not in ("added", "modified", "removed") or
                not isinstance(patch, str) or not patch or _PRIVATE.search(patch)):
            raise ValueError("unsupported-or-private-file")
        seen.add(path)
        counts = _counts(patch)
        if counts != (f["additions"], f["deletions"]):
            raise ValueError("incomplete-patch")
        totals = [a + b for a, b in zip(totals, counts)]
        pieces, current = [], ""
        for line in patch.splitlines(keepends=True):
            if len(line) > chunk_limit:
                raise ValueError("line-too-large")
            if len(current) + len(line) > chunk_limit:
                pieces.append(current)
                current = ""
            current += line
        if current:
            pieces.append(current)
        if "".join(pieces) != patch or len(batches) + len(pieces) > max_chunks:
            raise ValueError("coverage-budget-exhausted")
        for i, piece in enumerate(pieces, 1):
            batches.append({"path": path, "part": i, "parts": len(pieces),
                            "file_sha256": digest(patch), "sha256": digest(piece), "text": piece})
    if totals != [pr["additions"], pr["deletions"]]:
        raise ValueError("incomplete-pr-totals")
    return {"head": head, "base": base, "files": len(seen), "parts": batches,
            "approval": False, "scope": "text-patch-coverage-only"}
