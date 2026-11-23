"""Read-only descriptive contrast for two *different* Bob paper campaigns.

The result deliberately cannot choose a strategy or change trading policy.
Uses only already redacted paper_profit_summary rows: no database reads, no
original quotes, no issuer identities or order instructions.
"""
import math

PROFILE_A = "ema3000nov"
PROFILE_B = "early1000dec"
PROFILES = (PROFILE_A, PROFILE_B)
MIN_VALIDATION_CASES = 30


def _finite(value):
    return type(value) in (int, float) and math.isfinite(value)


def _cash(value):
    return round(value, 4) if _finite(value) and abs(value) < 1e10 else None


def _count(value):
    return value if type(value) is int and 0 <= value <= 100000 else None


def _phase(value, phase):
    item = value.get(phase) if isinstance(value, dict) else None
    if not isinstance(item, dict):
        return {"cases": None, "modelNetEur": None}
    count = _count(item.get("cases"))
    net = _cash(item.get("modelNetEur"))
    if count is None or count and net is None:
        return {"cases": None, "modelNetEur": None}
    return {"cases": count, "modelNetEur": net if count else None}


def _one(row):
    if not isinstance(row, dict) or row.get("source") != "saved-virtual-control":
        return None
    capital = row.get("initialCapitalEur")
    equity = row.get("equityEur")
    profit = row.get("modelProfitEur")
    costs = row.get("exampleCostsDebitedEur")
    start = row.get("startAt")
    checked = row.get("checkedAt")
    if not all(_finite(x) for x in (capital, equity, profit, costs, start, checked)):
        return None
    if capital <= 0 or equity < 0 or costs < 0 or start <= 0 or checked < start:
        return None
    # Do not assemble an attractive result from mismatched or corrupted
    # snapshots. Costs are assumed ledger debits, not real broker fees.
    if abs(equity - capital - profit) > .03:
        return None
    fwd = row.get("forwardEvidence")
    exit_review = row.get("modelExitReview")
    cumul = (exit_review.get("cumulative") if
             isinstance(exit_review, dict) and exit_review.get("status") == "observed"
             else None)
    return {
        "profile": row["profile"],
        "startAt": start,
        "checkedAt": checked,
        "initialCapitalEur": _cash(capital),
        "modelEquityEur": _cash(equity),
        "modelReturnPct": round(100 * profit / capital, 4),
        "modelProfitEur": _cash(profit),
        "assumedCostsDebitedEur": _cash(costs),
        # A decomposition of the ACCOUNT ledger balance, not an actual gross
        # product return and not necessarily a complete exit-event history.
        "modelProfitBeforeAssumedDebitsEur": _cash(profit + costs),
        "forwardCalibration": _phase(fwd, "calibration"),
        "forwardValidation": _phase(fwd, "validation"),
        "forwardExcluded": _count(fwd.get("excluded")) if isinstance(fwd, dict) else None,
        "recentExitReviewed": _count(cumul.get("reviewed")) if isinstance(cumul, dict) else None,
        "recentExitModeled": _count(cumul.get("modeledEvaluated")) if isinstance(cumul, dict) else None,
        "recentExitUnpriced": _count(cumul.get("unpriced")) if isinstance(cumul, dict) else None,
        "exitFullHistoryRead": False,
        "netProductVerified": False,
    }


def compare(rows):
    """Return non-causal, safe, sanitized comparison from summary rows."""
    base = {
        "status": "unavailable", "profiles": list(PROFILES),
        "readOnly": True, "realOrders": False,
        "strategyWinnerConfirmed": False, "causalAdvantageVerified": False,
        "pairedTradeHistoryVerified": False, "originalProductNetVerified": False,
        "automaticallyChangePolicies": False,
        "scope": "current-paper-controls-not-paired-original-trade-history",
    }
    if not isinstance(rows, list):
        return dict(base, reasonCodes=["account-controls-unavailable"])
    chosen = {r.get("profile"): r for r in rows
              if isinstance(r, dict) and r.get("profile") in PROFILES}
    a = _one(chosen.get(PROFILE_A))
    b = _one(chosen.get(PROFILE_B))
    if a is None or b is None:
        return dict(base, reasonCodes=["source-incomplete-or-inconsistent"])

    reasons = ["unpaired-entries-and-exits", "broker-net-unverified",
               "full-exit-history-unavailable"]
    if a["initialCapitalEur"] != b["initialCapitalEur"]:
        reasons.append("different-initial-capital")
    if a["startAt"] != b["startAt"]:
        reasons.append("different-start-times")
    if abs(a["checkedAt"] - b["checkedAt"]) > 60000:
        reasons.append("different-snapshot-times")
    if any(x[phase]["cases"] is None or
           x[phase]["cases"] < MIN_VALIDATION_CASES
           for x in (a, b)
           for phase in ("forwardCalibration", "forwardValidation")):
        reasons.append("insufficient-forward-validation-cases")
    if a["forwardExcluded"] is None or b["forwardExcluded"] is None:
        reasons.append("forward-exclusions-not-observed")
    elif a["forwardExcluded"] or b["forwardExcluded"]:
        reasons.append("forward-evidence-exclusions")
    if any(x["recentExitUnpriced"] is None or x["recentExitUnpriced"] > 0
           for x in (a, b)):
        reasons.append("unpriced-exit-reflections")
    return dict(base,
                status="descriptive-only",
                checkedAt=max(a["checkedAt"], b["checkedAt"]),
                modelReturnGapPercentagePoints=round(
                    a["modelReturnPct"] - b["modelReturnPct"], 4),
                reasonCodes=reasons,
                accounts=[a, b],
                note="Unequal capital and start windows, tiny unpaired holdouts. "
                     "A lower model return or higher cost share does not prove "
                     "the entry or exit rule caused the result.")
