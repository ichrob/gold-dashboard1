"""Offline verification of review coverage receipts, not an approval authority."""
import json

from review_coverage import digest


def _canonical(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=True)


def manifest(coverage):
    """Bind every exact part to one head/base pair without copying patch text."""
    parts = []
    for p in coverage["parts"]:
        if digest(p["text"]) != p["sha256"]:
            raise ValueError("patch-digest-mismatch")
        parts.append({k: p[k] for k in ("path", "part", "parts", "file_sha256", "sha256")})
    if not parts or len(parts) > 32:
        raise ValueError("invalid-manifest")
    paths = {p["path"] for p in parts}
    if len(paths) != coverage["files"]:
        raise ValueError("invalid-manifest")
    for path in paths:
        group = [p for p in coverage["parts"] if p["path"] == path]
        if ([p["part"] for p in group] != list(range(1, len(group) + 1)) or
                any(p["parts"] != len(group) for p in group) or
                any(p["file_sha256"] != digest("".join(x["text"] for x in group)) for p in group)):
            raise ValueError("invalid-file-coverage")
    body = {"head": coverage["head"], "base": coverage["base"], "parts": parts}
    return {**body, "manifest_sha256": digest(_canonical(body))}


def verify(coverage, receipts, *, current_head, current_base):
    """Check trusted collector receipts only. Never consume raw model verdicts.

    A collector must independently authenticate its provider responses. This
    function does not authenticate identities, certify semantics, check CI,
    access credentials or post a GitHub review. Even a complete set is not an
    authorization; an independent whole-change review remains necessary.
    """
    m = manifest(coverage)
    if (m["head"], m["base"]) != (current_head, current_base):
        raise ValueError("stale-revision")
    expected = {(p["path"], p["part"]): p["sha256"] for p in m["parts"]}
    if not isinstance(receipts, list) or len(receipts) != len(expected):
        raise ValueError("missing-or-extra-receipts")
    seen = set()
    findings = 0
    for r in receipts:
        key = (r["path"], r["part"])
        if (key not in expected or key in seen or
                r["sha256"] != expected[key] or
                r["manifest_sha256"] != m["manifest_sha256"] or
                r["head"] != current_head or r["base"] != current_base):
            raise ValueError("receipt-binding-mismatch")
        if r["status"] != "complete" or r["finish_reason"] != "STOP":
            raise ValueError("incomplete-provider-result")
        if type(r["findings"]) is not int or r["findings"] < 0:
            raise ValueError("invalid-findings")
        findings += r["findings"]
        seen.add(key)
    return {"coverage_complete": True, "parts": len(seen), "findings": findings,
            "manifest_sha256": m["manifest_sha256"], "approval": False,
            "whole_change_review_required": True}
