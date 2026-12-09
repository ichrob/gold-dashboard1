"""Research-only rejection and evidence gate; never grants production permission."""
import argparse
import hashlib
import json
import math
import os
from pathlib import Path

VERSION="bob-2580-research-gate-v1"
SOURCE_SHA="ef24df726a5bf132f2e481bbb2b68a0a2fc446399a4129607ada50f1252dc2c8"
COHORTS=("development","validation")
COSTS=("1","2")
NAMES=tuple(sorted(n+s for n in ("trend","trend_pullback","fibonacci")
                   for s in ("_control","_mtf")))
# Exploratory thresholds fixed after viewing these old cohorts. They do not
# constitute independent out-of-sample proof. No live permission is returned.
MIN_TRADES=100
MIN_PF=1.1
MAX_DD=15.


def number(x):
    return type(x) in (float,int) and math.isfinite(x)


def evaluate(doc):
    if any(k in os.environ for k in ("RENDER","RENDER_SERVICE_ID","RENDER_EXTERNAL_URL")):
        raise ValueError("external executor required")
    if doc.get("schemaVersion")!=1:
        raise ValueError("unknown evidence schema")
    studies=doc.get("studies")
    if not isinstance(studies,list) or len(studies)!=2:
        raise ValueError("both completed study receipts required")
    if {s.get("kind") for s in studies}!={"unscaled_baseline","risk_sized_mtf"}:
        raise ValueError("incorrect study set")
    for s in studies:
        if (s.get("sourceSha256")!=SOURCE_SHA or s.get("holdoutScored") is not False
            or s.get("productNetValidated") is not False
            or s.get("fullHistoryAccepted") is not False):
            raise ValueError("unrecognized provenance or false validation status")
        if set(s["counts"])!=set(COHORTS) or set(s["metrics"])!=set(COHORTS):
            raise ValueError("missing or unexpected cohort")
        for cohort in COHORTS:
            n=s["counts"][cohort]["bars"]
            if type(n) is not int or n<=0:
                raise ValueError("missing source rows")
    baseline=next(s for s in studies if s["kind"]=="unscaled_baseline")
    mtf=next(s for s in studies if s["kind"]=="risk_sized_mtf")
    if mtf.get("validationReused") is not True:
        raise ValueError("reused validation must be labeled")
    if any(baseline["counts"][c]["bars"]!=mtf["counts"][c]["bars"] for c in COHORTS):
        raise ValueError("different input coverage")
    reasons={}
    for cohort in COHORTS:
        if set(mtf["metrics"][cohort])!=set(NAMES):
            raise ValueError("unexpected candidate set")
    for name in NAMES:
        rejected=[]
        for cohort in COHORTS:
            row=mtf["metrics"][cohort][name]
            if row.get("unresolvedPosition") is not False or row.get("unfilledAtCohortEnd") is not False:
                rejected.append(cohort+":unsettled_boundary")
            entries,closed=row.get("entries"),row.get("closedTrades")
            if type(entries) is not int or type(closed) is not int or entries<0 or closed<0 or closed>entries:
                raise ValueError("bad entry/exit counts")
            if entries!=closed:
                rejected.append(cohort+":unmatched_trades")
            if set(row["costs"])!={"0","1","2","4","8","24"}:
                raise ValueError("cost model incomplete")
            for cost in COSTS:
                m=row["costs"][cost]
                prefix=cohort+":cost_"+cost+":"
                if type(m.get("trades")) is not int or m["trades"]!=closed:
                    raise ValueError("inconsistent trade count")
                if m["trades"]<MIN_TRADES:
                    rejected.append(prefix+"too_few_trades")
                for key in ("netPct","profitFactor","closedDrawdownPct","expectancyBps"):
                    if not number(m.get(key)):
                        rejected.append(prefix+"missing_"+key)
                if not number(m.get("profitFactor")) or m["profitFactor"]<MIN_PF:
                    rejected.append(prefix+"profit_factor")
                if not number(m.get("netPct")) or m["netPct"]<=0:
                    rejected.append(prefix+"net_return")
                if not number(m.get("expectancyBps")) or m["expectancyBps"]<=0:
                    rejected.append(prefix+"expectancy")
                if not number(m.get("closedDrawdownPct")) or not 0<=m["closedDrawdownPct"]<=MAX_DD:
                    rejected.append(prefix+"drawdown")
        reasons[name]=rejected
    eligible=[n for n in NAMES if not reasons[n]]
    return dict(version=VERSION,
                status="research_candidates_need_independent_review" if eligible else "no_qualified_candidate",
                researchCandidates=eligible,rejections=reasons,
                thresholds=dict(minClosedTradesPerCohort=MIN_TRADES,minProfitFactor=MIN_PF,
                                maxClosedDrawdownPct=MAX_DD,costBpsPerSide=[1,2]),
                independentValidation=False,holdoutOpened=False,
                holdoutPermitted=False,productionApproved=False,automaticOrder=False,
                liveRuleChanged=False,metricKind="research-only; not a live WAIT signal",
                blockers=["historical_calendar_and_tail","exact_bob_reference","true_vwap_volume",
                          "as_of_news_data","independent_frozen_holdout","verified_product_quotes_and_costs",
                          "natural_shadow_and_external_runtime_acceptance"])


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("evidence",type=Path)
    a=p.parse_args()
    with a.evidence.open("rb") as f:
        raw=f.read(100_001)
    if len(raw)>100_000:
        raise ValueError("evidence budget exceeded")
    report=evaluate(json.loads(raw))
    report["evidenceSha256"]=hashlib.sha256(raw).hexdigest()
    print(json.dumps(report,sort_keys=True,allow_nan=False))


if __name__=="__main__":
    main()
