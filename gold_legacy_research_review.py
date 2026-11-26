"""Research transition review from existing redacted diagnostics, no mutations.

Different ledger types remain separate. Never infer a closed position from
missing fields, and never promote estimated returns to real product evidence.
"""
import math

VERSION="gold-legacy-review-v1"
MAX_PROFILES=100


def _number(v):
    return v if type(v) in (int,float) and math.isfinite(v) else None


def transition_preflight(family, account, position):
    """Read-only missing-proof checklist; never issues a retirement receipt."""
    from paper_research_transition import CANDIDATES, COMPLETED_LEGACY
    profile=account.get("profile")
    if family!="regular" or profile not in CANDIDATES | COMPLETED_LEGACY:
        return dict(state="retain_unique_or_non_candidate",missing=[],ready=False)
    if profile in COMPLETED_LEGACY:
        state="completed_preservation_review"
    else:
        state="active_transition_review"
    missing=["original_archive_restore","central_scope_equivalence",
             "verified_transition_receipt"]
    if profile in CANDIDATES:
        missing.append("central_daily_report_live_acceptance")
    if position is not False:
        missing.append("unsettled_case_reconciliation" if position is True
                       else "open_case_evidence")
    start=_number(account.get("startAt"))
    end=_number(account.get("endAt"))
    checked=_number(account.get("checkedAt"))
    if not (start is not None and end is not None and checked is not None
            and 0<start<=end and checked>=start):
        missing.append("control_time_evidence")
    if any(_number(account.get(k)) is None for k in
           ("initialCapitalEur","realizedModelProfitEur","exampleCostsDebitedEur")):
        missing.append("capital_cost_evidence")
    return dict(state=state,missing=missing,ready=False)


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
                archiveVerified=False,stopAuthorized=False,
                startAt=_number(a.get("startAt")),endAt=_number(a.get("endAt")),
                transitionPreflight=transition_preflight(family,a,position)))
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


def risk_study_projection(independent):
    """Small forward-only risk report from the existing stored projection."""
    risk=independent.get("riskBudgetStudy") or {}
    sizing=risk.get("positionSizing") or {}
    daily=risk.get("dailyEvidence") or {}
    cost=risk.get("costImprovement") or {}
    def status(v):
        value=v.get("status")
        return value if value in ("collecting","descriptive-review-required",
            "awaiting-first-live-check","awaiting-first-eligible-entry",
            "awaiting-first-instrumented-check","observed") else "unavailable"
    def rows(source, names, fields):
        raw=source.get("arms")
        if not isinstance(raw,list):
            return []
        out=[]
        for name in names:
            matches=[x for x in raw if isinstance(x,dict) and x.get("arm")==name]
            if len(matches)==1:
                out.append(dict(arm=name,**{k:_number(matches[0].get(k)) for k in fields}))
        return out
    risk_rows=rows(risk,("control3","extended5","researchOnly"),
        ("closed","wins","losses","unknown","knownNetAcrossIsolatedEpochsEur",
         "uniqueDailyCapBlocked","maxKnownClosedDrawdownWithinEpochEur"))
    size_rows=rows(sizing,("half","threeQuarter","control"),
        ("plannedStopRiskPct","netEur","costEur","averageAllocationEur",
         "wins","losses","maxClosedDrawdownEur"))
    current=daily.get("current")
    day=None
    if isinstance(current,dict) and isinstance(current.get("day"),str):
        day=dict(day=current["day"],firstObservedAt=_number(current.get("firstObservedAt")),
            lastObservedAt=_number(current.get("lastObservedAt")),
            gapsOver90s=_number(current.get("gapsOver90s")),arms=[])
        arms=current.get("arms") or {}
        for name in ("control3","extended5","researchOnly"):
            a=arms.get(name)
            if isinstance(a,dict):
                day["arms"].append(dict(arm=name,**{k:_number(a.get(k)) for k in
                    ("closed","unknown","netEur","assumedCostsEur","capBlocked")}))
    previous=daily.get("previousObservedDayTotals")
    previous_summary=None
    if isinstance(previous,dict):
        previous_summary=dict(observedDays=_number(previous.get("observedDays")),
            gapsOver90s=_number(previous.get("gapsOver90s")),arms=[])
        for name in ("control3","extended5","researchOnly"):
            a=(previous.get("arms") or {}).get(name)
            if isinstance(a,dict):
                previous_summary["arms"].append(dict(arm=name,**{k:_number(a.get(k))
                    for k in ("closed","netEur","unknown","assumedCostsEur",
                              "positiveNetDays","negativeNetDays","zeroNetDays")}))
    cost_summary=dict(status=status(cost),**{k:_number(cost.get(k)) for k in
        ("closed","unknown","baselineNetEur","entryFilterNetEur",
         "profitProtectionNetEur","combinedNetEur","filteredClosed",
         "filteredWins","filteredLosses","improvedProtection","worsenedProtection")})
    return dict(status=status(risk),checkedAt=_number(risk.get("checkedAt")),
        arms=risk_rows,positionSizing=dict(status=status(sizing),
            pairedClosed=_number(sizing.get("pairedClosed")),unknown=_number(sizing.get("unknown")),
            arms=size_rows),daily=dict(status=status(daily),current=day,
                previousObservedDayTotals=previous_summary),costImprovement=cost_summary,
        modelOnly=True,realOrders=False,productNetVerified=False,
        continuousFundedAccount=False,strategyWinnerConfirmed=False)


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
    result["riskStudy"]=risk_study_projection(independent)
    result["studyCatalog"]=[dict(id="ema_paired_forward",status=(independent.get("emaPairedForwardCohort") or {}).get("status","unavailable"),
        recommendation="retain_unique_prospective_cohort"),
        dict(id="risk_budget",status=(independent.get("riskBudgetStudy") or {}).get("status","unavailable"),
        recommendation="retain_unique_prospective_cohort"),
        dict(id="position_size",status=result["riskStudy"]["positionSizing"]["status"],
             recommendation="retain_unique_prospective_cohort"),
        dict(id="confirmed_scenarios",status="not_integrated",recommendation="review_for_transition"),
        dict(id="reaction_and_timing",status="not_integrated",recommendation="review_for_transition"),
        dict(id="source_quality_and_push",status="separate_operational_tests",recommendation="retain_operational_monitoring")]
    return result
