"""Research transition review from existing redacted diagnostics, no mutations.

Different ledger types remain separate. Never infer a closed position from
missing fields, and never promote estimated returns to real product evidence.
"""
import math

VERSION="gold-legacy-review-v1"
MAX_PROFILES=100


def _number(v):
    return v if type(v) in (int,float) and math.isfinite(v) else None


def review(areas, *, observed_at):
    if not isinstance(areas,dict) or not isinstance(observed_at,str) or not observed_at:
        raise ValueError("dated diagnostics required")
    profit=areas.get("paperProfitEvidence") or {}
    runtime=areas.get("simulationRuntimeBrief") or {}
    raw=profit.get("rows") or []
    independent=(areas.get("independentIntradayPaper") or {}).get("accounts") or []
    if not isinstance(raw,list) or not isinstance(independent,list) or len(raw)+len(independent)>MAX_PROFILES:
        raise ValueError("bounded profile inventory required")
    rows=[]
    seen=set()
    for family,values in (("regular",raw),("independent",independent)):
        for a in values:
            if not isinstance(a,dict) or not isinstance(a.get("profile"),str):
                raise ValueError("invalid profile")
            identity=(family,a["profile"])
            if identity in seen:
                raise ValueError("duplicate profile")
            seen.add(identity)
            if family=="regular":
                status=a.get("status")
                closed=_number(a.get("realizedModelProfitEur"))
                net=_number(a.get("modelProfitEur"))
                # Regular diagnostic summary omits explicit position evidence.
                position=None
                unknown=None
                recommendation=("archive_summary_candidate" if status=="completed" else
                                "review_for_transition")
            else:
                status="observed"
                closed=_number(a.get("knownClosedNetSumAcrossIndependentEpochsEur"))
                net=_number(a.get("modelProfitEur"))
                position=a.get("positionOpen")
                position=position if type(position) is bool else None
                unknown=_number(a.get("inconclusive"))
                recommendation="retain_prospective_evidence"
            if position is True:
                recommendation="keep_monitoring_open_virtual_position"
            rows.append(dict(family=family,profile=a["profile"],status=status,
                closedModelNetEur=closed,currentModelProfitEur=net,
                openVirtualPosition=position,unknownOutcomes=unknown,
                continuousAccountReturnVerified=False,
                productNetVerified=False,recommendation=recommendation,
                archiveVerified=False,stopAuthorized=False))
    return dict(version=VERSION,observedAt=observed_at,readOnly=True,
                actualOrders=False,liveRuleChanged=False,retirementPerformed=False,
                fullHistoryVerified=False,rows=rows,
                expectedRegularProfiles=runtime.get("profilesObserved"),
                regularCoverageComplete=(type(runtime.get("profilesObserved")) is int
                    and runtime["profilesObserved"]==len(raw)),
                releaseGates=["durable_original_results_and_replay",
                    "research_center_live_and_coverage_verified",
                    "paired_old_new_overlap_and_scope_equivalence",
                    "explicit_no_new_entry_drain_or_position_reconciliation",
                    "retain_unique_prospective_cohorts",
                    "per_profile_retirement_receipt_and_rollback"],
                note="Review suggestions only. No stop, deletion, broker action or automatic rule change.")
