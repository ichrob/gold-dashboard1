"""Read-only storage inventory from existing half-hour samples and catalog estimates.

Never reads evidence payloads or changes retention. Allocations include indexes
and TOAST; no logical reduction is represented as physical volume savings.
"""
GROUPS = {
    "decisions": ("review-archive", ("bob_decision_audit", "bob_decision_outcomes", "bob_decision_harvest_cursor")),
    "quality": ("review-archive", ("bob_metric_checks",)),
    "diagnostics": ("review-archive", ("bob_diagnostic_history", "bob_diagnostics")),
    "phoneImages": ("review-archive", ("bob_android_list_images",)),
    "market": ("protect", ("bob_candle_evidence", "bob_candle_checkpoints", "bob_spot_observations")),
    "improvements": ("review-archive", ("bob_improvement_observations", "bob_cold_observation_objects")),
    "simulation": ("protect", ("bob_paper_control", "bob_paper_cases", "bob_paper_days", "bob_paper_products", "bob_paper_final_receipts", "bob_paper_final_receipt_scan", "bob_paper_eval_daily", "bob_paper_eval_cursor", "bob_shadow_study_control")),
    "testsStudies": ("protect", ("bob_entry_exit_comparison", "bob_test_repairs", "bob_research_replays", "bob_strategy_lab_daily", "bob_strategy_lab_revisions")),
    "research": ("protect", ("bob_youtube_feed_archive", "bob_research_transcripts", "bob_research_requests", "bob_research_enhancements", "bob_research_ai_requests")),
    "products": ("protect", ("bob_degiro_product_audit", "bob_list_price_pairs")),
}
OTHER = ("unclassifiedRelations", "databaseOther")
LIMIT = 10**13


def _bytes(value):
    return value if type(value) is int and 0 <= value <= LIMIT else None


def _sample(row):
    if not isinstance(row, (tuple, list)) or len(row) < 3:
        return None
    slot, size, relations = row[:3]
    if _bytes(slot) is None or _bytes(size) is None or not isinstance(relations, dict):
        return None
    if not relations or any(type(name) is not str or _bytes(value) is None for name, value in relations.items()):
        return None
    # Concurrent growth or inconsistent metadata is not an invented residual.
    if sum(relations.values()) > size:
        return None
    return slot, size, relations


def _split(sample):
    _, size, relations = sample
    groups = {key: set(names) & relations.keys() for key, (_, names) in GROUPS.items()}
    groups["unclassifiedRelations"] = set(relations) - set().union(*groups.values())
    totals = {key: sum(relations[name] for name in names) for key, names in groups.items()}
    totals["databaseOther"] = size - sum(relations.values())
    return groups, totals


def report(samples, tables):
    """Return one coherent snapshot; daily growth requires an exact 24h pair."""
    missing = {"status": "not-observed", "readOnly": True, "physicalBytesFreed": None,
               "deletionAuthorized": False, "rows": []}
    if not isinstance(samples, (list, tuple)) or not samples:
        return missing
    latest = _sample(samples[0])
    if latest is None:
        return dict(missing, status="inconsistent-snapshot")
    slot, size, relations = latest
    baseline = next((candidate for row in samples[1:]
                     if (candidate := _sample(row)) is not None
                     and candidate[0] == slot - 86400), None)
    groups, totals = _split(latest)
    previous = _split(baseline)[1] if baseline and set(baseline[2]) == set(relations) else None
    # Existing top-12 catalog estimate; never full COUNT(*) or partial-as-total.
    estimates = {row[0]: (row[2], row[3]) for row in tables
                 if isinstance(row, (list, tuple)) and len(row) >= 4
                 and type(row[0]) is str and _bytes(row[2]) is not None
                 and _bytes(row[3]) is not None}
    rows = []
    for key, total in totals.items():
        names = groups.get(key, set())
        covered = names & estimates.keys()
        complete = bool(names) and covered == names
        rows.append({
            "category": key, "allocatedBytes": total,
            "relationCount": len(names) if key != "databaseOther" else None,
            "estimatedRows": sum(estimates[name][0] for name in names) if complete else None,
            "estimatedDeadRows": sum(estimates[name][1] for name in names) if complete else None,
            "rowEstimateCoverage": len(covered) if key != "databaseOther" else None,
            "dailyGrowthBytes": total - previous[key] if previous is not None else None,
            "policy": GROUPS[key][0] if key in GROUPS else "inventory-needed",
            "neededBytes": None, "archivableBytes": None, "physicalBytesFreed": None,
        })
    return dict(missing, status="observed", sampleAt=slot, databaseBytes=size,
                baselineAt=baseline[0] if previous is not None else None,
                rows=rows, scope="sampled-relation-allocation-not-provider-volume",
                rowEstimateScope="current-catalog-estimates-not-historical-counts")


def project(value):
    """Whitelist fixed category IDs and numeric fields for private diagnostics."""
    if not isinstance(value, dict):
        return report([], [])
    out = report([], [])
    status = value.get("status")
    if status != "observed":
        if status == "inconsistent-snapshot":
            out["status"] = status
        return out
    if not isinstance(value.get("rows"), list):
        return out
    expected = set(GROUPS) | set(OTHER)
    seen = set()
    rows = []
    for row in value["rows"]:
        if not isinstance(row, dict):
            return out
        key = row.get("category")
        if type(key) is not str or key not in expected or key in seen:
            return out
        total = _bytes(row.get("allocatedBytes"))
        if total is None:
            return out
        seen.add(key)
        delta = row.get("dailyGrowthBytes")
        rows.append(dict(category=key, allocatedBytes=total,
                         relationCount=_bytes(row.get("relationCount")),
                         estimatedRows=_bytes(row.get("estimatedRows")),
                         estimatedDeadRows=_bytes(row.get("estimatedDeadRows")),
                         rowEstimateCoverage=_bytes(row.get("rowEstimateCoverage")),
                         dailyGrowthBytes=delta if type(delta) is int and abs(delta) <= LIMIT else None,
                         policy=GROUPS[key][0] if key in GROUPS else "inventory-needed",
                         neededBytes=None, archivableBytes=None, physicalBytesFreed=None))
    size = _bytes(value.get("databaseBytes"))
    slot = _bytes(value.get("sampleAt"))
    if seen != expected or size is None or slot is None or sum(r["allocatedBytes"] for r in rows) != size:
        return out
    baseline = _bytes(value.get("baselineAt"))
    if baseline != slot - 86400:
        baseline = None
        for row in rows:
            row["dailyGrowthBytes"] = None
    return dict(out, status="observed", sampleAt=slot, databaseBytes=size,
                baselineAt=baseline, rows=rows,
                scope="sampled-relation-allocation-not-provider-volume",
                rowEstimateScope="current-catalog-estimates-not-historical-counts")
