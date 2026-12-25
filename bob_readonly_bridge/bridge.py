"""Bob read-only snapshot bridge. No network I/O, broker client, order or write endpoint."""
from __future__ import annotations
from datetime import datetime, timezone
from decimal import Decimal, InvalidOperation
import json, re, hashlib, argparse
from pathlib import Path
from typing import Any

VERSION = "bob-readonly-bridge-v2"
MAX_ITEMS = 1000
CURRENCIES = {"CHF", "EUR", "USD", "GBP", "JPY", "CAD", "AUD", "SEK", "NOK", "DKK"}
TERM_FIELDS = ("ko", "ratio", "strike", "currency", "direction", "type", "underlying", "maturity", "lastTradingDay", "issuer", "quanto")
STATES = {"EXECUTED","REJECTED","PENDING","ACCEPTED","CANCELED","PARTIAL_CANCELED","CANCEL_PENDING","PARTIAL","REPLACE_PENDING","REPLACED","EXPIRED","STOPPED","SUSPENDED","QUEUED","TRIGGERED","ACTIVATED","FAILED","PENDING_RISK_REVIEW","CONTINGENT_ORDER"}
def obj(x): return x if isinstance(x, dict) else {}
def arr(x):
    if not isinstance(x, list): return []
    if len(x)>MAX_ITEMS: raise ValueError("too many records")
    return x
def label(x, cap=200): return x if isinstance(x,str) and 0<len(x)<=cap else None
def currency(x): return x if isinstance(x,str) and x in CURRENCIES else None
def stamp(x):
    if not isinstance(x,str): return None
    try:
        d=datetime.fromisoformat(x.replace("Z","+00:00"))
        return d.astimezone(timezone.utc).isoformat() if d.tzinfo else None
    except ValueError: return None
def time_num(x):
    v=stamp(x)
    return datetime.fromisoformat(v).timestamp() if v else None
def money(x,allow_zero=False):
    if isinstance(x,bool) or not isinstance(x,(int,float,str,Decimal)): return None
    try:
        d=Decimal(str(x))
        if not d.is_finite() or abs(d)>Decimal("1e15") or d<0 or (not allow_zero and d==0) or abs(d.as_tuple().exponent)>18: return None
        return format(d.normalize(),"f")
    except (ValueError,InvalidOperation,OverflowError): return None
def isin(x):
    if not isinstance(x,str) or not re.fullmatch(r"[A-Z]{2}[A-Z0-9]{9}[0-9]",x): return None
    digits="".join(str(ord(c)-55) if c.isalpha() else c for c in x)
    return x if sum(sum(map(int,str(int(c)*(2 if i%2 else 1)))) for i,c in enumerate(reversed(digits)))%10==0 else None
def digest(x): return hashlib.sha256(json.dumps(x,sort_keys=True,separators=(",",":"),ensure_ascii=False,allow_nan=False).encode()).hexdigest()
def evidence_term(k,v):
    v=obj(v); raw=v.get("value")
    val=money(raw) if k in {"ko","ratio","strike"} else (currency(raw) if k=="currency" else (label(raw) if isinstance(raw,str) else (raw if isinstance(raw,bool) else None)))
    if val is None: return None
    return {"value":val,"source":label(v.get("source")),"originalAt":stamp(v.get("at")),"reviewedAt":stamp(v.get("reviewedAt")),"conditionVerified":v.get("conditionVerified") is True,"validityUnconfirmed":v.get("validityUnconfirmed") is True}
def quote(v,now):
    v=obj(v); b,a=money(v.get("bid")),money(v.get("ask")); bt,at=stamp(v.get("bidAt")),stamp(v.get("askAt"))
    ages=[now-time_num(x) for x in (bt,at) if x]
    return {"bid":b,"ask":a,"bidAt":bt,"askAt":at,"currency":currency(v.get("currency")),"source":label(v.get("source")),"isinBound":v.get("isinBound") is True,"researchOnly":True,
            "pairValid":bool(b and a and Decimal(b)<=Decimal(a)), "timestampsFresh":len(ages)==2 and all(0<=x<=90 for x in ages),"brokerExecutableProven":False}
def product(raw,imported,now):
    raw=obj(raw); i=isin(raw.get("isin"))
    if not i: raise ValueError("invalid ISIN")
    old=obj(imported); terms=obj(obj(raw.get("fieldRecovery")).get("observations"))
    fields={k:evidence_term(k,terms[k]) for k in TERM_FIELDS if k in terms}; fields={k:v for k,v in fields.items() if v is not None}
    c=currency(raw.get("nativeCurrency")); hc=currency(old.get("currency")); tc=obj(fields.get("currency")).get("value")
    direction=raw.get("direction") if raw.get("direction") in ("LONG","SHORT") else None
    delta=[x for x in (c,hc,tc) if x]
    conflicts=[]
    if len(set(delta))>1: conflicts.append("CURRENCY_CONFLICT")
    if direction and obj(fields.get("direction")).get("value") not in (None,direction): conflicts.append("DIRECTION_CONFLICT")
    displayed={k:money(old.get(k)) for k in ("displayedBid","displayedAsk","displayedKo","displayedLeverage")}
    displayed.update({"currency":hc,"observedAt":stamp(old.get("observedAt")),"originalSourceAt":stamp(old.get("sourceTime")),"displayedTime":label(old.get("displayedTime")),"researchOnly":True,"brokerExecutableProven":False})
    missing=[s for s in arr(raw.get("missing")) if isinstance(s,str) and len(s)<=100]
    state=label(raw.get("state"))
    return {"isin":i,"direction":direction,"currency":c,"currencyConflict":"CURRENCY_CONFLICT" in conflicts,"conflicts":conflicts,"sourceState":state,"source":label(raw.get("source")),
            "missing":missing,"terms":fields,"quotes":[quote(q,now) for q in arr(raw.get("sourceObservations"))],"historicalHandy":displayed if old else None,
            "quoteSourceAt":stamp(raw.get("quoteSourceAt")),"leverageSourceAt":stamp(raw.get("leverageSourceAt")),"researchOnly":True,"tradeApproved":False,"brokerExecutableProven":False}
def order(raw):
    raw=obj(raw); ref=label(raw.get("brokerage_order_id"),256)
    if not ref: raise ValueError("missing broker order ID")
    legs=[]
    for leg in arr(raw.get("legs")):
        leg=obj(leg); instrument=obj(leg.get("instrument"))
        # A ticker, FIGI, description or product label is NOT an ISIN.
        legs.append({"isin":isin(instrument.get("isin")),"side":leg.get("action") if leg.get("action") in ("BUY","SELL") else None,
            "reportedStatus":label(leg.get("status")),"quantity":money(leg.get("total_quantity")),"filledQuantity":money(leg.get("filled_quantity"),True),
            "executionPrice":money(leg.get("execution_price"))})
    status=raw.get("status")
    return {"brokerOrderRef":ref,"reportedStatus":status if status in STATES else "UNKNOWN","currency":currency(raw.get("price_currency")),
            "orderType":label(raw.get("order_type")),"limit":money(raw.get("limit_price")),"stop":money(raw.get("stop_price")),"placedAt":stamp(raw.get("time_placed")),"executionAt":stamp(raw.get("time_executed")),
            "executionPrice":money(raw.get("execution_price")),"legs":legs,"source":"snaptrade_order_history","sourceFreshnessConfirmed":False,"executionMatched":False}
def activity(raw):
    raw=obj(raw)
    # Activities have their own identifiers and are NOT order records.
    return {"activityRef":label(raw.get("id"),256),"type":raw.get("type") if raw.get("type") in ("BUY","SELL") else "OTHER",
        "currency":currency(raw.get("currency")),"isin":isin(raw.get("isin")),"tradeDate":label(raw.get("trade_date")),
        "price":money(raw.get("price")),"units":money(raw.get("units")),"source":"snaptrade_cached_activity","orderCorrelationProven":False}
def build(doc):
    doc=obj(doc); now=time_num(doc.get("fetchedAt"))
    if now is None: raise ValueError("fetchedAt required")
    audit=obj(doc.get("audit")); mobile=obj(doc.get("handy")); st=obj(doc.get("snaptrade")); connection=obj(st.get("connection"))
    if audit.get("readOnly") is not True or audit.get("status")!="ok": raise ValueError("not a successful Bob read-only audit")
    if audit.get("total") != len(arr(audit.get("items"))) or not stamp(audit.get("lastCheckedAt")) or not stamp(audit.get("listUploadedAt")): raise ValueError("invalid audit coverage/time")
    if time_num(audit["listUploadedAt"])>now or time_num(audit["lastCheckedAt"])>now: raise ValueError("future audit")
    if connection.get("broker")!="DEGIRO" or connection.get("type")!="read" or connection.get("disabled") is not False or connection.get("allowsTrading") is not False: raise ValueError("not an active read-only DEGIRO source")
    if not stamp(st.get("ordersFetchedAt")) or time_num(st.get("ordersFetchedAt"))>now or st.get("personalFree") is not True or st.get("ordersReadSucceeded") is not True: raise ValueError("no verified free successful order read")
    def index(items, fn):
        out={}
        for x in arr(items):
            k=fn(obj(x))
            if not k or k in out: raise ValueError("duplicate or invalid key")
            out[k]=x
        return out
    latest=index(mobile.get("items"),lambda x:isin(x.get("isin")))
    current=index(audit.get("items"),lambda x:isin(x.get("isin")))
    products=[product(v,latest.get(k),now) for k,v in sorted(current.items())]
    orders=[order(v) for _,v in sorted(index(st.get("orders"),lambda x:label(x.get("brokerage_order_id"),256)).items())]
    from receipt_evidence import enrich
    orders=enrich(orders,doc.get("receipts"))
    activities=[]
    if st.get("activitiesReadSucceeded") is True:
        activities=[activity(v) for _,v in sorted(index(st.get("activities"),lambda x:label(x.get("id"),256)).items())]
    return {"schema":VERSION,"fetchedAt":stamp(doc["fetchedAt"]),"auditAt":stamp(audit["lastCheckedAt"]),"listAt":stamp(audit["listUploadedAt"]),
            "handyImportedAt":stamp(mobile.get("receivedAt")),"handyRevision":mobile.get("revision"),"snaptradeOrdersFetchedAt":stamp(st.get("ordersFetchedAt")),
            "products":products,"orders":orders,"activities":activities,"activitiesReadSucceeded":st.get("activitiesReadSucceeded") is True,"sourceScope":"READ_ONLY_OBSERVATIONS_NO_EXECUTION","realOrdersCreated":0}
def summary(s):
    p=s["products"]; o=s["orders"]
    candidates=[x for x in p if x["sourceState"] and x["sourceState"]!="terminated" and not x["sourceState"].startswith("excluded")]
    from collections import Counter
    return {"schema":VERSION,"fetchedAt":s["fetchedAt"],"auditAt":s["auditAt"],"listAt":s["listAt"],"handyImportedAt":s["handyImportedAt"],"handyRevision":s["handyRevision"],"snaptradeOrdersFetchedAt":s["snaptradeOrdersFetchedAt"],"products":len(p),
        "knownCurrency":sum(bool(x["currency"]) for x in p),"nonExcludedNonTerminatedProducts":len(candidates),"nonExcludedNonTerminatedWithCurrency":sum(bool(x["currency"]) for x in candidates),"nonExcludedNonTerminatedWithQuoteTime":sum(bool(x["quoteSourceAt"]) for x in candidates),"currencyCounts":dict(Counter(x["currency"] or "UNKNOWN" for x in p)),"productStates":dict(Counter(x["sourceState"] for x in p)),"historicalHandy":sum(x["historicalHandy"] is not None for x in p),
        "withTerms":sum(bool(x["terms"]) for x in p),"withKO":sum("ko" in x["terms"] for x in p),"withRatio":sum("ratio" in x["terms"] for x in p),"withHistoricalKO":sum(bool(obj(x["historicalHandy"]).get("displayedKo")) for x in p),
        "withSourceQuoteTime":sum(bool(x["quoteSourceAt"]) for x in p),"currencyConflicts":sum(x["currencyConflict"] for x in p),"orders":len(o),"reportedOrderStates":dict(Counter(x["reportedStatus"] for x in o)),
        "receiptIdentityMatches":sum(x["receiptEvidence"]["state"]=="EXACT_REF_SIDE_QTY_RECEIPT_PENDING_AUTH" for x in o),"receiptEvidenceStates":dict(Counter(x["receiptEvidence"]["state"] for x in o)),"activities":len(s["activities"]),"activitiesReadSucceeded":s["activitiesReadSucceeded"],"activitiesWithCurrency":sum(bool(x["currency"]) for x in s["activities"]),"activityOrderMatches":0,"ordersWithCurrency":sum(bool(x["currency"]) for x in o),"ordersWithISIN":sum(len(x["legs"])==1 and bool(x["legs"][0]["isin"]) for x in o),"approvedProducts":0,"brokerExecutionMatches":0,"realOrdersCreated":0}
def compare(s,manual):
    """Compare only an explicitly referenced, manually submitted broker order; never executes."""
    m=obj(manual); ref=label(m.get("brokerOrderRef"),256)
    i=isin(m.get("isin")); c=currency(m.get("currency")); q=money(m.get("quantity")); l=money(m.get("limit")); z=money(m.get("stop")); side=m.get("side")
    typ=m.get("orderType","LIMIT")
    if not all([ref,i,c,q]) or side not in ("BUY","SELL") or typ not in ("LIMIT","STOP","STOP_LIMIT","MARKET"):
        return {"state":"INVALID_REFERENCE","executionMatched":False}
    if ((typ in ("LIMIT","STOP_LIMIT")) != bool(l) or (typ in ("STOP","STOP_LIMIT")) != bool(z)
            or (m.get("limit") is not None and l is None) or (m.get("stop") is not None and z is None)):
        return {"state":"INVALID_REFERENCE","executionMatched":False}
    found=[x for x in s["orders"] if x["brokerOrderRef"]==ref]
    if len(found)!=1: return {"state":"NOT_OBSERVED","executionMatched":False}
    o=found[0]; leg=o["legs"][0] if len(o["legs"])==1 else {}
    receipt=obj(o.get("receiptEvidence")); receipt_ok=receipt.get("state")=="EXACT_REF_SIDE_QTY_RECEIPT_PENDING_AUTH"
    if receipt.get("state") in ("RECEIPT_CONFLICT","AMBIGUOUS_RECEIPTS","INVALID_RECEIPT"):
        return {"state":receipt["state"],"executionMatched":False,"receiptEvidenceState":receipt["state"]}
    ei=leg.get("isin") or (receipt.get("isin") if receipt_ok else None)
    ec=o["currency"] or (receipt.get("currency") if receipt_ok else None)
    mismatches=[]; absent=[]
    for k,actual,want in (("isin",ei,i),("currency",ec,c),("side",leg.get("side"),side),("quantity",leg.get("quantity"),q)) + ((("limit",o["limit"],l),) if typ in ("LIMIT","STOP_LIMIT") else ()) + ((("stop",o.get("stop"),z),) if typ in ("STOP","STOP_LIMIT") else ()):
        if actual is None: absent.append(k)
        elif actual!=want: mismatches.append(k)
    if len(o["legs"])!=1: absent.append("single_leg")
    if o["orderType"]!=typ: mismatches.append("order_type")
    state="MISMATCH" if mismatches else "INSUFFICIENT_EVIDENCE" if absent else "HISTORICAL_RECEIPT_IDENTITY_MATCH" if receipt_ok and (not leg.get("isin") or not o["currency"]) else "REPORTED_ORDER_MATCH"
    return {"state":state,"missing":absent,"mismatched":mismatches,"reportedStatus":o["reportedStatus"],"executionMatched":False,
            "receiptEvidenceState":receipt.get("state"),"note":"Read-only comparison. Receipt identity may corroborate historical fields; no independent proof of execution price, fill, sender authenticity or fresh broker state."}
def replace_snapshot(old,new):
    # Fresh fetches may refresh orders independently; never roll back product list/evidence.
    for k in ("fetchedAt","listAt","auditAt","snaptradeOrdersFetchedAt"):
        a,b=time_num(old.get(k)),time_num(new.get(k))
        if a is not None and (b is None or b<a): raise ValueError("snapshot rollback: "+k)
    if old["listAt"]==new["listAt"] and {x["isin"] for x in old["products"]}!={x["isin"] for x in new["products"]}: raise ValueError("same list timestamp with conflicting membership")
    if old["snaptradeOrdersFetchedAt"]==new["snaptradeOrdersFetchedAt"]:
        # A late email receipt can enrich evidence, but cannot silently change
        # the order-history payload associated with the SAME host read.
        def provider_rows(s):
            return [{k:v for k,v in o.items() if k!="receiptEvidence"} for o in s["orders"]]
        if provider_rows(old)!=provider_rows(new):
            raise ValueError("same order read timestamp with conflicting provider observations")
    return new
def load_snapshot(path):
    f=Path(path)
    if f.stat().st_size>8_000_000: raise ValueError("snapshot too large")
    return build(json.loads(f.read_text()))
if __name__=="__main__":
    p=argparse.ArgumentParser(); p.add_argument("snapshot"); args=p.parse_args()
    print(json.dumps(summary(load_snapshot(args.snapshot)),ensure_ascii=False,sort_keys=True))
