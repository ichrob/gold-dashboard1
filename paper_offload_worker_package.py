"""Offline packaging and evidence comparison for the isolated #2310 probe.

No Cloudflare API calls, credentials, production checkpoint, deploy or job.
Actual host observations must come from an authorized provider readback.
"""
import hashlib
import io
import json
import math
import zipfile
from pathlib import Path

SOURCE_FILES = ("entry_opportunity_study.py", "paper_offload_entry_pilot.py",
                "paper_offload_worker_probe.py")
PROBE_NAME = "bob-paper-synthetic-probe"
CONFIG = {
    "name": PROBE_NAME,
    "main": "src/paper_offload_worker_probe.py",
    "compatibility_date": "2026-11-30",
    "compatibility_flags": ["python_workers", "disable_python_external_sdk"],
    "workers_dev": False,
    "preview_urls": False,
}
PROJECT = """[project]
name = "bob-paper-synthetic-probe"
version = "0.1.0"
requires-python = ">=3.12"
dependencies = []

[dependency-groups]
dev = ["workers-py", "workers-runtime-sdk"]
"""
SCENARIOS = {"/probe/winter", "/probe/summer"}


def encoded(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":"),
                      allow_nan=False).encode("utf-8")


def sha(raw):
    return hashlib.sha256(raw).hexdigest()


def build(root):
    """Return deterministic bytes and manifest; does not install dependencies."""
    root = Path(root)
    files = {"src/" + name: (root / name).read_bytes() for name in SOURCE_FILES}
    files["wrangler.json"] = encoded(CONFIG)
    files["pyproject.toml"] = PROJECT.encode("utf-8")
    manifest = {name: sha(data) for name, data in sorted(files.items())}
    files["source-manifest.json"] = encoded(manifest)
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        for name, data in sorted(files.items()):
            info = zipfile.ZipInfo(name, (1980, 1, 1, 0, 0, 0))
            info.compress_type = zipfile.ZIP_DEFLATED
            archive.writestr(info, data)
    return buffer.getvalue(), manifest


def finite(value):
    return type(value) in (float, int) and math.isfinite(value)


def compare_responses(reference, samples, *, version, provider_cpu_by_request):
    """Compare authenticated-observation inputs supplied by an operator.

    This does not authenticate the observations, prove the plan, verify quota
    or authorize deployment. No inferred CPU from wall time. Each CPU sample
    must already be independently correlated to the same provider request ID.
    """
    if set(reference) != SCENARIOS or not isinstance(version, str) or not version:
        raise ValueError("reference-or-version")
    seen = set()
    matched = {path: 0 for path in SCENARIOS}
    cpu = []
    issues = []
    for row in samples:
        rid, path = row.get("requestId"), row.get("scenario")
        if not isinstance(rid, str) or not rid or rid in seen:
            issues.append("missing-or-duplicate-request-id")
            continue
        seen.add(rid)
        if path not in SCENARIOS or row.get("workerVersion") != version:
            issues.append("wrong-scenario-or-version")
            continue
        if row.get("httpStatus") != 200 or row.get("body") != reference[path]:
            issues.append("response-mismatch")
            continue
        matched[path] += 1
        observation = provider_cpu_by_request.get(rid, {})
        value = observation.get("cpuMs")
        if (observation.get("workerVersion") != version
                or observation.get("requestId") != rid
                or not finite(value) or value < 0):
            issues.append("provider-cpu-missing")
            continue
        cpu.append(value)
        if value > 10:
            issues.append("free-cpu-limit-exceeded")
    if any(matched[path] == 0 for path in SCENARIOS):
        issues.append("scenario-not-observed")
    return {"matched": matched, "cpuSamples": len(cpu),
            "maxProviderCpuMs": max(cpu, default=None),
            "issues": sorted(set(issues)),
            "comparisonPassed": not issues,
            "productionAuthorized": False,
            "planAndQuotaVerified": False}
