"""Offline comparison of compact #2580 metrics against original external job logs.

This verifies exact fields in independently acquired logs, not authenticity of a
caller-supplied log or permission to open the holdout. No network, execution of
historical strategies, Render, or account access.
"""
import argparse
import hashlib
import json
import math
import os
import re
from pathlib import Path

from bob_long_history_research_gate import SOURCE_SHA, evaluate

VERSION = "bob-2580-original-evidence-verify-v1"
MAX_LOG_BYTES = 2_000_000
MAX_EVIDENCE_BYTES = 100_000
SOURCE_COMMIT = "8a133f5bf704babc4633ed76afb4e9a85aa184ae"
STUDIES = {
    "unscaled_baseline": ("e7c7a525c7167e3d55e591d5158ec1d0bbc8b8a1", 47892992977, 146887935118),
    "risk_sized_mtf": ("c16925e2ed588850513817b7b91f6206276f1dcf", 47897448873, 146903735474),
}
BASELINE_NAMES = frozenset(("adaptive", "breakout", "fibonacci", "no_trade_control",
    "random_control", "range", "trend", "trend_filtered_breakout", "trend_pullback", "volatility_breakout"))
MTF_NAMES = frozenset(("fibonacci_control", "fibonacci_mtf", "trend_control", "trend_mtf",
    "trend_pullback_control", "trend_pullback_mtf"))
COSTS = frozenset(("0", "1", "2", "4", "8", "24"))
COHORTS = frozenset(("development", "validation"))
BASE_METRICS = frozenset(("closedDrawdownPct", "expectancyBps", "grossBreakEvenBpsPerSide",
    "netPct", "profitFactor", "trades"))
MTF_METRICS = BASE_METRICS - {"grossBreakEvenBpsPerSide"}
MTF_EXTRA = frozenset(("entries", "closedTrades", "gapExits", "unresolvedPosition", "unfilledAtCohortEnd"))
LINE = re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:\.\d+)?Z\s+(\{.*\})$")


def read_bounded(path, maximum):
    with Path(path).open("rb") as handle:
        raw = handle.read(maximum + 1)
    if len(raw) > maximum:
        raise ValueError("evidence byte limit")
    return raw


def original_report(raw):
    """Require exactly one timestamped full JSON result in an original job log."""
    if not isinstance(raw, bytes) or not raw or len(raw) > MAX_LOG_BYTES:
        raise ValueError("invalid log size")
    reports = []
    for line in raw.decode("utf-8").splitlines():
        match = LINE.match(line)
        if not match:
            continue
        obj = json.loads(match.group(1))
        if isinstance(obj, dict) and {"report", "sourceProof", "upstreamCommit"} <= obj.keys():
            reports.append(obj)
    if len(reports) != 1:
        raise ValueError("exactly one original result required")
    return reports[0]


def same(a, b):
    # Compact JSON normalizes whole-valued numbers (100.0 -> 100). Compare
    # mathematical values exactly; bool and null cannot stand in for numbers.
    if type(a) in (int, float) and type(b) in (int, float):
        return math.isfinite(a) and math.isfinite(b) and a == b
    return json.dumps(a, sort_keys=True, allow_nan=False, separators=(",", ":")) == json.dumps(
        b, sort_keys=True, allow_nan=False, separators=(",", ":"))


def verify(doc, logs):
    if any(k in os.environ for k in ("RENDER", "RENDER_SERVICE_ID", "RENDER_EXTERNAL_URL")):
        raise ValueError("external executor required")
    if not isinstance(doc, dict) or doc.get("schemaVersion") != 1 or doc.get("sourceCommit") != SOURCE_COMMIT:
        raise ValueError("unexpected compact evidence identity")
    if set(logs) != set(STUDIES) or not isinstance(doc.get("studies"), list) or len(doc["studies"]) != 2:
        raise ValueError("both exact original job logs required")
    seen = set()
    checked = 0
    log_hashes = {}

    def equal(a, b, name):
        nonlocal checked
        checked += 1
        if not same(a, b):
            raise ValueError("original evidence differs: " + name)

    for study in doc["studies"]:
        kind = study.get("kind")
        if kind not in STUDIES or kind in seen:
            raise ValueError("unexpected study identity")
        seen.add(kind)
        commit, run_id, job_id = STUDIES[kind]
        if (study.get("commit"), study.get("runId"), study.get("jobId")) != (commit, run_id, job_id):
            raise ValueError("original external job identity mismatch")
        orig = original_report(logs[kind])
        rep = orig["report"]
        proof = orig["sourceProof"]
        if proof.get("sha256") != SOURCE_SHA or orig.get("upstreamCommit") != SOURCE_COMMIT:
            raise ValueError("original source identity mismatch")
        equal(proof["sha256"], study["sourceSha256"], kind + ":source")
        equal(orig["upstreamCommit"], doc["sourceCommit"], kind + ":sourceCommit")
        for key in ("holdoutScored", "productNetValidated", "fullHistoryAccepted"):
            equal(rep[key], study[key], kind + ":" + key)
            if rep[key] is not False:
                raise ValueError("independent gate not satisfied")
        for key in ("automaticOrder", "liveRuleChanged"):
            if rep.get(key) is not False:
                raise ValueError("unexpected live action")
        if kind == "risk_sized_mtf":
            equal(rep["validationReused"], study["validationReused"], "validationReused")
            if study["validationReused"] is not True:
                raise ValueError("2024 must remain exploratory")
        names = BASELINE_NAMES if kind == "unscaled_baseline" else MTF_NAMES
        metrics = BASE_METRICS if kind == "unscaled_baseline" else MTF_METRICS
        count_fields = {"bars", "segments", "shortSegments"} if kind == "unscaled_baseline" else {"bars", "segments"}
        for group in (study["counts"], study["metrics"], rep["counts"], rep["results"]):
            if set(group) != COHORTS:
                raise ValueError("incomplete or additional cohort")
        for cohort in sorted(COHORTS):
            if set(study["counts"][cohort]) != count_fields or set(rep["counts"][cohort]) != count_fields:
                raise ValueError("incomplete count fields")
            for key in sorted(count_fields):
                equal(rep["counts"][cohort][key], study["counts"][cohort][key], f"{kind}:{cohort}:{key}")
            rows, original = study["metrics"][cohort], rep["results"][cohort]
            expected_original = {f"{name}:{cost}" for name in names for cost in COSTS} if kind == "unscaled_baseline" else set(names)
            if set(rows) != names or set(original) != expected_original:
                raise ValueError("candidate projection incomplete")
            for name in sorted(names):
                row = rows[name]
                fields = {"costs"} if kind == "unscaled_baseline" else {"costs"} | MTF_EXTRA
                if set(row) != fields or set(row["costs"]) != COSTS:
                    raise ValueError("incomplete compact candidate")
                if kind == "risk_sized_mtf":
                    for key in sorted(MTF_EXTRA):
                        equal(original[name][key], row[key], f"{kind}:{cohort}:{name}:{key}")
                    if set(original[name]["costResults"]) != COSTS:
                        raise ValueError("incomplete original cost set")
                for cost in sorted(COSTS):
                    values = row["costs"][cost]
                    source = original[f"{name}:{cost}"] if kind == "unscaled_baseline" else original[name]["costResults"][cost]
                    if set(values) != metrics:
                        raise ValueError("incomplete compact metric projection")
                    for key in sorted(metrics):
                        equal(source[key], values[key], f"{kind}:{cohort}:{name}:{cost}:{key}")
        log_hashes[kind] = hashlib.sha256(logs[kind]).hexdigest()
    gate = evaluate(doc)
    return dict(version=VERSION, status="compact_projection_matches_original_logs",
        comparedFields=checked, logSha256=log_hashes, gateStatus=gate["status"],
        researchCandidates=gate["researchCandidates"], independentValidation=False,
        originalLogAuthenticityEstablished=False, holdoutPermitted=False, productionApproved=False,
        automaticOrder=False, liveRuleChanged=False)


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("evidence", type=Path)
    p.add_argument("baseline_log", type=Path)
    p.add_argument("mtf_log", type=Path)
    args = p.parse_args()
    raw = read_bounded(args.evidence, MAX_EVIDENCE_BYTES)
    result = verify(json.loads(raw), {
        "unscaled_baseline": read_bounded(args.baseline_log, MAX_LOG_BYTES),
        "risk_sized_mtf": read_bounded(args.mtf_log, MAX_LOG_BYTES),
    })
    result["evidenceSha256"] = hashlib.sha256(raw).hexdigest()
    print(json.dumps(result, sort_keys=True))


if __name__ == "__main__":
    main()
