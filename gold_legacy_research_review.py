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
                # Older diagnostic summaries omit explicit position evidence.
                position=a.get("positionOpen")
                position=position if type(position) is bool else None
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
            if position is None and family=="regular":
                recommendation="position_evidence_required"
            if position is True:
                recommendation="keep_monitoring_open_virtual_position"
            rows.append(dict(family=family,profile=a["profile"],status=status,
                closedModelNetEur=closed,currentModelProfitEur=net,
                initialCapitalEur=_number(a.get("initialCapitalEur" if family=="regular" else "initialEur")),
                assumedCostsEur=_number(a.get("exampleCostsDebitedEur")),
                closedCases=_number(a.get("exits")),
                knownUnknownCapitalEur=_number(a.get("unknownPriorCapitalAtRiskEur")),
                controlCheckedAt=_number(a.get("checkedAt" if family=="regular" else "lastObservedAt")),
                openVirtualPosition=position,unknownOutcomes=unknown,
                continuousAccountReturnVerified=False,
                productNetVerified=False,recommendation=recommendation,
                archiveVerified=False,stopAuthorized=False))
    return dict(version=VERSION,observedAt=observed_at,readOnly=True,
                actualOrders=False,liveRuleChanged=False,retirementPerformed=False,
                fullHistoryVerified=False,rows=rows,
                expectedRegularProfiles=runtime.get("profilesObserved"),
                regularCoverageComplete=(type(runtime.get("profilesObserved")) is int
                    and runtime["profilesObserved"]==len(raw)
                    and all(a.get("status") not in (None,"unavailable") for a in raw)),
                releaseGates=["durable_original_results_and_replay",
                    "research_center_live_and_coverage_verified",
                    "paired_old_new_overlap_and_scope_equivalence",
                    "explicit_no_new_entry_drain_or_position_reconciliation",
                    "retain_unique_prospective_cohorts",
                    "per_profile_retirement_receipt_and_rollback"],
                note="Review suggestions only. No stop, deletion, broker action or automatic rule change.")


def read_controls(conn, *, observed_at):
    """One bounded SELECT of fixed regular controls plus indexed open existence.

    The caller owns a read-only transaction and timeout. No full case payload,
    case history, quote or personal account data is returned. The existing
    independent paper projection is used in a separate savepoint.
    """
    import paper_portfolios as portfolios
    import paper_profit_summary as summary
    selects=[]
    for profile in portfolios.POLICIES:
        tables=portfolios.names(profile)
        control=tables["bob_paper_control"]
        cases=tables["bob_paper_cases"]
        selects.append(f"""SELECT %s::text AS profile,
            jsonb_build_object('status',payload->'status','checkedAt',payload->'checkedAt',
                'startAt',payload->'startAt','endAt',payload->'endAt',
                'initialCapital',payload->'initialCapital','cash',payload->'cash',
                'equity',payload->'equity','totalProfit',payload->'totalProfit',
                'realizedProfit',payload->'realizedProfit','costsDebitedEur',payload->'costsDebitedEur') AS control,
            EXISTS(SELECT 1 FROM {cases} WHERE closed_at IS NULL LIMIT 1) AS position_open
            FROM {control} WHERE id=1""")
    records=conn.execute(" UNION ALL ".join(selects),tuple(portfolios.POLICIES)).fetchall()
    raw=[dict(control,profile=profile) for profile,control,_ in records if isinstance(control,dict)]
    positions={profile:position for profile,control,position in records if isinstance(control,dict)}
    profit=summary.snapshot(raw)
    for item in profit["rows"]:
        item["positionOpen"]=positions.get(item["profile"])
    try:
        with conn.transaction():
            conn.execute("SET LOCAL statement_timeout='700ms'")
            import independent_intraday_paper
            independent=independent_intraday_paper.report(conn)
    except Exception:
        independent={"status":"unavailable","accounts":[]}
    result=review(dict(paperProfitEvidence=profit,
                       simulationRuntimeBrief={"profilesObserved":len(portfolios.POLICIES)},
                       independentIntradayPaper=independent),observed_at=observed_at)
    result["independentStatus"]=independent.get("status","unavailable")
    result["scope"]="bounded_stored_controls_and_open_case_existence"
    # Unique prospective cohorts must not be treated as duplicate accounts.
    result["studyCatalog"]=[dict(id="ema_paired_forward",status=(independent.get("emaPairedForwardCohort") or {}).get("status","unavailable"),
        recommendation="retain_unique_prospective_cohort"),
        dict(id="risk_budget",status=(independent.get("riskBudgetStudy") or {}).get("status","unavailable"),
        recommendation="retain_unique_prospective_cohort"),
        dict(id="position_size",status="not_integrated",recommendation="retain_unique_prospective_cohort"),
        dict(id="confirmed_scenarios",status="not_integrated",recommendation="review_for_transition"),
        dict(id="reaction_and_timing",status="not_integrated",recommendation="review_for_transition"),
        dict(id="source_quality_and_push",status="separate_operational_tests",recommendation="retain_operational_monitoring")]
    return result
