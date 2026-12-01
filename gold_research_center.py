"""Shared offline research coordinator; compact report, no side effects.

Do not embed in the existing hourly replay envelope: its replay contract
covers different inputs and source files. The caller owns durable storage.
"""
import hashlib
import json
import math

import gold_intraday_research as lab
import gold_research_validation as validation
import gold_product_research as product
import gold_opportunity_research as opportunity
import gold_context_research as context
import gold_indicator_research as indicator
import gold_paired_structure_research as paired_structure

VERSION = "gold-research-center-v2-biquote"
MAX_REPORT_BYTES = 65536
MAX_WINDOWS = 1000
MIN_REVIEW_CASES = 30


def canonical(v):
    return json.dumps(v,sort_keys=True,separators=(",",":"),allow_nan=False).encode()


def metrics(result):
    keys=("trades","netPct","expectancyPct","hitRate","profitFactor",
          "maxDrawdownPct","long","short","meanMfePct","meanMaePct")
    return {k:result.get(k) for k in keys}


def _windows(rows, f):
    # Predeclared candidate windows: no outcome-driven scheduling.
    i=max(lab.WARMUP,len(rows)*2//3)
    windows=[]
    while i+60<len(rows) and len(windows)<MAX_WINDOWS:
        d=lab.signal("momentum",i,rows,f)
        if not d:
            i+=1
            continue
        windows.append(dict(start=rows[i]["openTime"]+lab.MINUTE,
                            end=rows[i]["openTime"]+60*lab.MINUTE,side=d))
        i+=61
    return windows


def _review(walk, audit):
    findings=[]
    if walk.get("status")!="descriptive_only":
        findings.append(dict(code="collect_walk_forward_evidence"))
    else:
        a,b,s=(walk[k] for k in ("selected","baseline","stress"))
        if min(a["trades"],b["trades"],s["trades"])<MIN_REVIEW_CASES:
            findings.append(dict(code="collect_more_closed_cases"))
        elif (a["netPct"]>max(0,b["netPct"]) and s["netPct"]>0
              and a["maxDrawdownPct"]<=b["maxDrawdownPct"]):
            findings.append(dict(code="candidate_for_frozen_forward_review",
                note="Historical proxy only; not independent prospective or product evidence."))
        else:
            findings.append(dict(code="no_robust_historical_advantage"))
    if audit.get("status")!="descriptive_only":
        findings.append(dict(code="collect_paired_opportunities"))
    else:
        standard=audit["costs"]["8"]
        stress=audit["costs"]["24"]
        for name in ("ema_only","confirmation_only","neither"):
            pairs=[(g[name]["accepted"],g["both_filters"]["accepted"])
                   for g in (standard,stress)]
            if all(min(a["cases"],b["cases"])>=MIN_REVIEW_CASES
                   and a["additiveNetPct"]>b["additiveNetPct"] for a,b in pairs):
                findings.append(dict(code="review_filter_in_independent_forward_cohort",
                                     policy=name))
    return findings


def run(raw, *, series=None, events=None):
    rows=lab.normalize(raw)
    # Hash source-bearing input too, not just normalized OHLC.
    evidence=dict(bars=len(rows),firstAt=rows[0]["openTime"] if rows else None,
                  lastAt=rows[-1]["openTime"] if rows else None,
                  sha256=hashlib.sha256(canonical(raw)).hexdigest(),
                  source=raw[0].get("source") if raw else None)
    base=dict(version=VERSION,evidence=evidence,productNetValidated=False,
              liveRuleChanged=False,automaticOrder=False,storageWritten=False)
    if len(rows)<2400:
        return dict(base,status="insufficient_data",requiredBars=2400,
                    findings=[dict(code="collect_original_minute_history")])
    matrix=lab.research(raw)
    walk=validation.validate(raw)
    audit=opportunity.audit(raw)
    f=lab.features(rows)
    leverage=product.compare_fixed_windows(raw,_windows(rows,f))
    external=context.study(raw,series or {},events or [])
    report=dict(base,status="descriptive_only",
        inputContextSha256=hashlib.sha256(canonical(dict(series=series or {},events=events or []))).hexdigest(),
        strategies={k:{part:metrics(v[part]) for part in ("discovery","holdout")}
                    for k,v in matrix["studies"].items()},
        walkForward=dict(status=walk["status"],
            folds=[{k:v for k,v in f.items() if k in ("trainStartAt","trainEndAt","testStartAt",
                     "testEndAt","selected","eligibleTrainingScores")} for f in walk["folds"]],
            selected=metrics(walk["selected"]),baseline=metrics(walk["baseline"]),
            stress=metrics(walk["stress"]),bootstrap=walk["bootstrap"],
            stressBootstrap=walk["stressBootstrap"],baselineBootstrap=walk["baselineBootstrap"]),
        opportunities=audit,leverageProxy=leverage,marketContext=external,indicatorStudy=indicator.study(raw),
        pairedStopResearch=paired_structure.study(rows,f),
        findings=_review(walk,audit),unavailable=["recorded_product_quote_adapter",
            "complete_macro_sources","marked_drawdown",
            "native_android_verification","independent_forward_results"],
        note="Research hypotheses only. No ranking from optimized holdout; no product or live approval.")
    if len(canonical(report))>MAX_REPORT_BYTES:
        raise ValueError("compact research report exceeds bound")
    return report


def from_existing_archive(*, now=None):
    """Read existing source-isolated in-memory archive; no provider/DB request.

    Current archive cap is 2,000 rows, below research minimum. Report
    insufficient data rather than reduce the minimum or splice providers.
    This is an explicit adapter, not a scheduled production integration.
    """
    import candle_reliability as archive
    with archive._LOCK:
        saved=list(archive._ROWS.get("biquote/1m") or [])
    checked=archive.validated("biquote/1m",saved,now=now)
    raw=[dict(b,openTime=int(b["openTime"])) for b in checked]
    return run(raw)
