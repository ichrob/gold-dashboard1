"""V3: read-only evidence health and order-history reconciliation.

There is no submission, automated decision, transaction retry, account login,
network connection or independently confirmed broker fill in this module.
"""
from collections import Counter
from copy import deepcopy
from datetime import datetime, timezone
from decimal import Decimal
from bridge import time_num, obj, stamp

MONITOR_VERSION = "bob-readonly-monitor-v3"
QUOTE_MAX_AGE = 90  # existing bridge threshold, seconds
ORDER_READ_MAX_AGE = 75 * 60  # hourly scheduled reads, 15 min grace
OPEN = {"PENDING","ACCEPTED","CANCEL_PENDING","REPLACE_PENDING","SUSPENDED","QUEUED","TRIGGERED","ACTIVATED","PENDING_RISK_REVIEW","CONTINGENT_ORDER"}
TERMINAL = {"EXECUTED","REJECTED","CANCELED","PARTIAL_CANCELED","REPLACED","EXPIRED","STOPPED","FAILED"}

def clock():
    return datetime.now(timezone.utc).timestamp()

def age_state(value, now, limit):
    t = time_num(value)
    if t is None: return "MISSING"
    if t > now: return "FUTURE"
    return "FRESH" if now-t <= limit else "STALE"

def at_read(snapshot, now=None):
    """Never present an old reference quote as still fresh at read time."""
    now = clock() if now is None else now
    s = deepcopy(snapshot)
    for p in s["products"]:
        for q in p["quotes"]:
            q["timestampsFreshAtSnapshot"] = q["timestampsFresh"]
            q["timestampsFresh"] = q["timestampsFreshAtSnapshot"] is True and all(age_state(q.get(k), now, QUOTE_MAX_AGE)=="FRESH" for k in ("bidAt","askAt"))
            q["brokerExecutableProven"] = False
    return s

def product_state(p):
    state = p.get("sourceState")
    if state=="terminated" or (isinstance(state,str) and state.startswith("excluded")):
        return "EXCLUDED_OR_TERMINATED"
    if p.get("conflicts"): return "CONFLICT"
    if not p.get("currency"): return "CURRENCY_MISSING"
    pairs = [q for q in p["quotes"] if q.get("pairValid") is True and q.get("isinBound") is True and q.get("currency")==p.get("currency") and q.get("bidAt") and q.get("askAt")]
    if not pairs: return "NO_TIMESTAMPED_REFERENCE_PAIR"
    if any(q["timestampsFresh"] for q in pairs): return "FRESH_REFERENCE_ONLY"
    return "STALE_OR_FUTURE_REFERENCE_ONLY"

def lifecycle(o):
    """Classifies *reported* order lifecycle, not proof of a broker fill."""
    state = o["reportedStatus"]
    issues = []
    legs = o["legs"]
    if len(legs)!=1:
        issues.append("SINGLE_LEG_NOT_PROVEN")
    else:
        leg = legs[0]
        a,b = leg.get("quantity"),leg.get("filledQuantity")
        if a is None or b is None: issues.append("FILL_QUANTITY_UNAVAILABLE")
        else:
            total,filled=Decimal(a),Decimal(b)
            if filled>total: issues.append("OVERFILL")
            if state=="EXECUTED" and filled!=total: issues.append("EXECUTED_QUANTITY_CONFLICT")
            if state=="PARTIAL" and not (0<filled<total): issues.append("PARTIAL_QUANTITY_CONFLICT")
            if state=="PARTIAL_CANCELED" and not (0<filled<total): issues.append("PARTIAL_CANCELED_QUANTITY_CONFLICT")
            if state in {"REJECTED","FAILED"} and filled>0: issues.append("REJECTION_WITH_FILL")
    category = ("REPORTED_EXECUTED" if state=="EXECUTED" else
                "REPORTED_PARTIAL" if state=="PARTIAL" else
                "REPORTED_TERMINAL" if state in TERMINAL else
                "REPORTED_OPEN" if state in OPEN else "UNKNOWN")
    return category, issues

def health(snapshot, now=None):
    now = clock() if now is None else now
    s = at_read(snapshot,now)
    categories = Counter(product_state(p) for p in s["products"])
    order_states, issues = Counter(), Counter()
    for o in s["orders"]:
        state, problems = lifecycle(o)
        order_states[state] += 1
        issues.update(problems)
    return {"monitorSchema":MONITOR_VERSION,"scope":"READ_ONLY_OBSERVATIONS",
            "checkedAt":datetime.fromtimestamp(now,timezone.utc).isoformat(),
            "snapshotAt":s["fetchedAt"],"productAuditAt":s["auditAt"],
            "orderReadAt":s["snaptradeOrdersFetchedAt"],
            "snapshotReadAge":age_state(s["fetchedAt"],now,ORDER_READ_MAX_AGE),
            "orderReadAge":age_state(s["snaptradeOrdersFetchedAt"],now,ORDER_READ_MAX_AGE),
            "providerStateFreshnessVerified":False,
            "productReferenceStates":dict(categories),"reportedOrderCategories":dict(order_states),
            "orderEvidenceWarnings":dict(issues),"productsBrokerExecutableProven":0,
            "brokerExecutionVerified":0,"realOrdersCreated":0,"canSubmitOrder":False}

def delta(previous, current):
    """No inference from history omissions or repeated records; no side effects."""
    if previous is None:
        return {"baseline":"NONE","newlyObserved":0,"changed":0,"unchanged":0,"noLongerObserved":0,"warnings":{}}
    a={o["brokerOrderRef"]:o for o in previous["orders"]}
    b={o["brokerOrderRef"]:o for o in current["orders"]}
    warnings=Counter()
    changed=unchanged=0
    for k in a.keys() & b.keys():
        x,y=a[k],b[k]
        if x==y:
            unchanged+=1
            continue
        changed+=1
        if x["reportedStatus"] in TERMINAL and y["reportedStatus"]!=x["reportedStatus"]:
            warnings["TERMINAL_STATUS_CHANGED"]+=1
        if len(x["legs"])==len(y["legs"])==1:
            u,v=x["legs"][0],y["legs"][0]
            if any(u.get(k) is not None and v.get(k) is not None and u[k]!=v[k] for k in ("isin","side","quantity")):
                warnings["ORDER_IDENTITY_CHANGED"]+=1
            f,g=u.get("filledQuantity"),v.get("filledQuantity")
            if f is not None and g is not None and Decimal(g)<Decimal(f):
                warnings["REPORTED_FILL_DECREASED"]+=1
        if x["currency"] and y["currency"] and x["currency"]!=y["currency"]:
            warnings["ORDER_CURRENCY_CHANGED"]+=1
    return {"baseline":"PREVIOUS_VALID_SNAPSHOT_IN_PROCESS",
            "newlyObserved":len(b.keys()-a.keys()),"changed":changed,"unchanged":unchanged,
            "noLongerObserved":len(a.keys()-b.keys()),"warnings":dict(warnings)}
