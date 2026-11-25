"""Independent future shadow review, no real products or live policy promotion."""
from datetime import date, timedelta
from zoneinfo import ZoneInfo

import gold_intraday_research as lab
import gold_research_validation as validation

VERSION="gold-frozen-forward-v2-session-warmup"
ZONE=ZoneInfo("Europe/Zurich")
MIN_SESSIONS=20
MIN_TRADES=30
MAX_ATTEMPTS=40


def _empty():
    return dict(sessions=0,trades=0,additiveNetPct=0.)


def protocol():
    return dict(version=VERSION,engine=lab.VERSION,hold=60,
                costs=[8,24],baseline="trend",session="08:00-19:00 Europe/Zurich; first 200 bars warmup")


def _candidate(report):
    walk=report.get("walkForward") or {}
    folds=walk.get("folds") or []
    if walk.get("status")!="descriptive_only" or not folds:
        return None
    chosen=folds[-1].get("selected")
    return chosen if chosen in validation.CANDIDATES and chosen!="trend" else None


def advance(raw, report, previous, *, now):
    if now.tzinfo is None:
        raise ValueError("aware clock required")
    local=now.astimezone(ZONE)
    day=local.date().isoformat()
    old=(previous or {}).get("forwardReview")
    common=dict(protocol=protocol(),automaticOrder=False,liveRuleChanged=False,
                productNetValidated=False)
    if old and old.get("protocol")!=protocol():
        return dict(common,status="protocol_changed_review_required")
    if not old or old.get("status")=="awaiting_candidate":
        candidate=_candidate(report)
        if not candidate or not (report.get("evidence") or {}).get("source"):
            return dict(common,status="awaiting_candidate")
        return dict(common,status="collecting",candidate=candidate,
            frozenAt=int(now.timestamp()*1000),lastDay=day,attempts=0,
            source=(report.get("evidence") or {}).get("source"),
            unknownSessions=0,skippedWeekdays=0,arms={str(c):{k:_empty() for k in ("candidate","baseline")}
                                    for c in (8,24)})
    if old.get("status")!="collecting" or old.get("lastDay","")>=day:
        return old
    import copy
    state=copy.deepcopy(old)
    gap=(local.date()-date.fromisoformat(old["lastDay"])).days
    skipped=sum((local.date()-timedelta(days=i)).weekday()<5
                for i in range(1,gap)) if gap<=366 else None
    if skipped is None:
        return dict(common,status="protocol_changed_review_required")
    state["skippedWeekdays"]=state.get("skippedWeekdays",0)+skipped
    state["lastDay"]=day
    state["attempts"]+=1+skipped
    start=local.replace(hour=8,minute=0,second=0,microsecond=0)
    end=local.replace(hour=19,minute=0,second=0,microsecond=0)
    first=int(start.timestamp()*1000)
    stop=int(end.timestamp()*1000)
    rows=lab.normalize(raw)
    by_time={b["openTime"]:b for b in rows}
    required=range(first,stop,lab.MINUTE)
    if (local.weekday()>=5 or first<=old["frozenAt"] or now<end
            or not all(t in by_time for t in required)
            or not raw or raw[0].get("source")!=old.get("source")):
        state["unknownSessions"]+=1
        state["lastObservation"]="unknown_session"
    else:
        sample=[by_time[t] for t in required]
        f=lab.features(sample)
        for cost in (8,24):
            for name,strategy in (("candidate",state["candidate"]),("baseline","trend")):
                score=lab.evaluate(sample,f,lab.WARMUP,len(sample),strategy,60,
                                   cost=cost,return_trades=True)
                a=state["arms"][str(cost)][name]
                a["sessions"]+=1
                a["trades"]+=score["trades"]
                a["additiveNetPct"]+=100*sum(t["net"] for t in score["tradeEvidence"])
        state["lastObservation"]="complete_session"
    groups=state["arms"]
    enough=all(a["sessions"]>=MIN_SESSIONS and a["trades"]>=MIN_TRADES
               for g in groups.values() for a in g.values())
    if enough:
        better=all(g["candidate"]["additiveNetPct"]>
                   max(0,g["baseline"]["additiveNetPct"]) for g in groups.values())
        state["status"]="independent_review_candidate" if better else "no_forward_advantage"
    elif state["attempts"]>=MAX_ATTEMPTS:
        state["status"]="insufficient_forward_evidence"
    return state
