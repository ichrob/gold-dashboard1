"""Reproduce the supplemental research rejection from existing external logs.

No market download, strategy execution, account access, or live permission.
Original log authenticity must be established independently by job identity.
"""
import argparse
import hashlib
import json
import math
import os
import re
from pathlib import Path

SOURCE_SHA = "ef24df726a5bf132f2e481bbb2b68a0a2fc446399a4129607ada50f1252dc2c8"
SOURCE_COMMIT = "8a133f5bf704babc4633ed76afb4e9a85aa184ae"
ARCHIVE_ROWS = 2032041
MAX_LOG = 2_000_000
LINE = re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:\.\d+)?Z\s+(\{.*\})$")
JOBS = {
    "tick": ("6a9e6a6ee9057d8af3aa824495776fc444bf7cce", 47920888836, 146983239861, "tick_anchor_and_gap_inventory_only"),
    "news": ("7969a317da4815181b54812c2eb2f24f6507fdf2", 47939008551, 147047218522, "scheduled_bls_response_exploration_only"),
    "aurum": ("ad329bb554873264a20000e7f1b7ce9b07fb369c", 47946136842, 147071970796, "development_only"),
}
HORIZONS = (1,5,15,30,60,120,300)
NEWS_NAMES = {f"{d}min_{a}" for d in (5,15) for a in ("continuation","reversal")}
MIN_TRADES, MIN_PF, MAX_DD = 100, 1.1, 15.0


def require(ok, reason):
    if not ok:
        raise ValueError(reason)


def exact(obj, names):
    require(isinstance(obj, dict) and set(obj) == set(names), "incomplete candidate or cohort set")


def false_fields(obj, names):
    require(all(obj.get(k) is False for k in names), "unexpected or absent validation flags")


def count(value):
    require(type(value) is int and value >= 0, "invalid count")
    return value


def number(value):
    require(type(value) in (int,float) and math.isfinite(value), "invalid metric")
    return value


def original(raw, kind):
    require(isinstance(raw, bytes) and 0 < len(raw) <= MAX_LOG, "invalid log budget")
    lines = raw.decode("utf-8").splitlines()
    expected = JOBS[kind][0]
    require(any(re.fullmatch(r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:\.\d+)?Z\s+"+expected, line)
                for line in lines), "expected checkout not present in original log")
    result = []
    for line in lines:
        m = LINE.fullmatch(line)
        if m:
            obj = json.loads(m.group(1))
            if isinstance(obj, dict) and obj.get("status") == JOBS[kind][3]:
                result.append(obj)
    require(len(result) == 1, "exactly one original result required")
    return result[0]


def source_fields(obj):
    require(obj.get("sourceSha256") == SOURCE_SHA and obj.get("upstreamCommit") == SOURCE_COMMIT,
            "different source")


def metric_gate(costs, required, closed):
    exact(costs, required)
    failures = []
    output = {}
    for c in sorted(required, key=int):
        m = costs[c]
        n = count(m["trades"])
        require(n == closed, "trade count mismatch")
        net, pf, exp, dd = (number(m[k]) for k in ("netPct","profitFactor","expectancyBps","closedDrawdownPct"))
        require(pf >= 0 and dd >= 0, "invalid profit factor/drawdown")
        output[c] = dict(trades=n, netPct=net, profitFactor=pf, expectancyBps=exp, closedDrawdownPct=dd)
        if c in ("1","2"):
            if n < MIN_TRADES: failures.append(c+":too_few_trades")
            if net <= 0: failures.append(c+":net_return")
            if pf < MIN_PF: failures.append(c+":profit_factor")
            if exp <= 0: failures.append(c+":expectancy")
            if dd > MAX_DD: failures.append(c+":drawdown")
    return output, failures


def tick(obj):
    source_fields(obj)
    g, r = obj["gapInventory"], obj["report"]
    false_fields(g,("independentCalendarVerified","fullHistoryAccepted"))
    require(g.get("missingTradingMinutes") is None, "wall-clock gaps not confirmed trading gaps")
    require(count(g["observedBars"]) == ARCHIVE_ROWS, "archive count mismatch")
    exact(g["byUTCYear"],map(str,range(2021,2027)))
    require(sum(count(x["bars"]) for x in g["byUTCYear"].values()) == ARCHIVE_ROWS, "year count mismatch")
    require(sum(count(x) for x in g["gapLengthCounts"].values()) == count(g["observedGapTransitions"]), "gap count mismatch")
    false_fields(r,("automaticOrder","fullHistoryAccepted","holdoutScored","liveRuleChanged","productNetValidated","productionApproved","realVolumeAvailable","trueVWAPValidated"))
    require(r.get("validationReused") is True,"2024 provenance")
    exact(r["results"],("development","validation"))
    exact(r["counts"],("development","validation"))
    # Development begins 2021-12-07, NOT at the first archive day.
    # The exact count also matches the independently verified MTF receipt.
    expected = (729962,g["byUTCYear"]["2024"]["bars"])
    partial_2021 = expected[0]-sum(g["byUTCYear"][str(y)]["bars"] for y in (2022,2023))
    require(0<partial_2021<=g["byUTCYear"]["2021"]["bars"],"partial 2021 cohort mismatch")
    require(tuple(count(r["counts"][k]["bars"]) for k in ("development","validation")) == expected, "cohort input mismatch")
    arms = {}
    for cohort, group in r["results"].items():
        exact(group,("equal_weight_control","tick_weighted"))
        for name,row in group.items():
            closed=count(row["closedTrades"])
            false_fields(row,("unfilledAtCohortEnd","unresolvedPosition"))
            require(count(row["entries"]) == closed, "unmatched positions")
            cost, fail = metric_gate(row["costResults"],{"0","1","2","4","8","24"},closed)
            arms.setdefault(name,{})[cohort] = dict(costs=cost,rejections=fail)
    return dict(arms=arms,sourceRows=ARCHIVE_ROWS,byUTCYear={k:v["bars"] for k,v in g["byUTCYear"].items()},
        observedGapTransitions=g["observedGapTransitions"],missingTradingMinutes=None)


def news(obj):
    source_fields(obj)
    false_fields(obj,("actualReleaseArrivalVerified","automaticOrder","calendarCoverageComplete",
        "economicSurpriseAvailable","holdoutScored","liveRuleChanged","productNetValidated","productionApproved","trueNewsStrategyValidated"))
    require(obj.get("validationReused") is True and count(obj["eventCount"]) == 72,"scheduled event scope")
    require(obj.get("costBpsPerSide") == [1,2,8,24],"cost protocol mismatch")
    exact(obj["results"],("development","reused_2024"))
    arms={}
    for cohort, group in obj["results"].items():
        exact(group,("cpi","employment"))
        for kind, variants in group.items():
            exact(variants,NEWS_NAMES)
            for name,row in variants.items():
                n = count(row["events"])
                require(n == (24 if cohort=="development" else 12),"event count mismatch")
                status=row["status"]
                require(sum(count(x) for x in status.values()) == n,"event status mismatch")
                closed=count(status.get("closed",0))
                require(sum(count(x) for x in row["exitReasons"].values()) == closed,"exit count mismatch")
                costs, fail = metric_gate(row["costResults"],{"1","2","8","24"},closed)
                if status.get("unresolved_after_entry",0): fail.append("unresolved_after_entry")
                arms.setdefault(kind+":"+name,{})[cohort] = dict(events=n,status=status,costs=costs,rejections=fail)
    return dict(arms=arms,eventCount=72,calendarCoverageComplete=False)


def aurum(obj, years):
    p,r=obj["sourceProof"],obj["report"]
    require(p.get("sha256")==SOURCE_SHA and p.get("sourceCommit")==SOURCE_COMMIT and count(p["archiveRows"])==ARCHIVE_ROWS,
        "AURUM source mismatch")
    false_fields(p,("holdoutScored","independentCalendarVerified","observedAvailabilityVerified"))
    require(p.get("sampleStart")=="2022-01-01 00:00:00" and p.get("sampleEndExclusive")=="2025-01-01 00:00:00",
        "AURUM sample boundary mismatch")
    require(count(p["sampleRows"])==count(r["sourceRowsRead"])==sum(years[str(y)] for y in (2022,2023,2024)),
        "AURUM sample count mismatch")
    false_fields(r,("calibrated","holdoutScored","independentCalendarVerified","observedAvailabilityVerified","productNetVerified","productionEligible"))
    require(r.get("action")=="WAIT" and r.get("status")=="development_cfd_bid_regularized_only" and r.get("version")=="aurum-regularized-path-v2",
        "AURUM candidate identity")
    results={}
    for name in ("development","validation"):
        row=r[name]
        observed,paired,outside=(count(row[k]) for k in ("observed","paired","outside"))
        require(observed>0 and 0<paired<=observed and outside<=observed,"AURUM coverage mismatch")
        paths=row["paths"]
        require(tuple(x["minutes"] for x in paths)==HORIZONS,"AURUM horizon mismatch")
        scores=[]
        for x in paths:
            a=x["all"]; b=x["paired"]
            for k in ("halfBrier","priorBrier","ridgeBrier"):
                require(0<=number(a[k])<=1,"bad Brier")
            require(a["halfBrier"]==0.25,"wrong half baseline")
            for k in ("noChangeMAE","ridgeMAE","width"):
                require(number(a[k])>=0,"bad error/width")
            require(0<=number(a["coverage"])<=1,"bad band coverage")
            require(0<=number(b["ridgeBrier"])<=1 and 0<=number(b["analogBrier"])<=1,"bad paired Brier")
            scores.append(dict(minutes=x["minutes"],all=a,paired=b,
                beatsBothBrier=a["ridgeBrier"]<min(a["halfBrier"],a["priorBrier"]),
                beatsZeroMAE=a["ridgeMAE"]<a["noChangeMAE"]))
        results[name]=dict(observed=observed,paired=paired,outside=outside,paths=scores)
    return dict(trainingDays=count(r["trainingDays"]),sampleRows=p["sampleRows"],cohorts=results)


def evaluate(logs):
    require(not any(k in os.environ for k in ("RENDER","RENDER_SERVICE_ID","RENDER_EXTERNAL_URL")),"external executor required")
    exact(logs,JOBS)
    t=tick(original(logs["tick"],"tick"))
    n=news(original(logs["news"],"news"))
    a=aurum(original(logs["aurum"],"aurum"),t["byUTCYear"])
    candidates=[]
    for kind,r in (("tick",t),("news",n)):
        for arm,groups in r["arms"].items():
            if all(not v["rejections"] for v in groups.values()):
                candidates.append(kind+":"+arm)
    path_r=a["cohorts"]["validation"]["paths"]
    return dict(version="bob-2580-supplemental-evidence-v1",sourceSha256=SOURCE_SHA,
        provenance={k:dict(commit=v[0],runId=v[1],jobId=v[2],logSha256=hashlib.sha256(logs[k]).hexdigest()) for k,v in JOBS.items()},
        tick=t,news=n,aurum=a,exploratoryTradeCandidates=candidates,
        aurumValidationBeatsBothBrier=sum(x["beatsBothBrier"] for x in path_r),
        aurumValidationBeatsZeroMAE=sum(x["beatsZeroMAE"] for x in path_r),
        status="supplemental_research_only",independentValidation=False,originalLogAuthenticityEstablished=False,
        holdoutPermitted=False,productionApproved=False,automaticOrder=False,liveRuleChanged=False)


def main():
    p=argparse.ArgumentParser(description=__doc__)
    for k in JOBS: p.add_argument(k,type=Path)
    args=p.parse_args()
    logs={}
    for k in JOBS:
        with getattr(args,k).open("rb") as f: logs[k]=f.read(MAX_LOG+1)
    print(json.dumps(evaluate(logs),sort_keys=True,allow_nan=False,separators=(",",":")))


if __name__=="__main__": main()
