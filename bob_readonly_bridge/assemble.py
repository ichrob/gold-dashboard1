"""Assemble a minimized snapshot from host-acquired existing MCP reads, not broker calls.
Inputs are private original result JSON objects in the formats described in README.
The host must pin the read-only connection/account before getting orders and activities.
Never put inputs, outputs, brokerage identifiers or credentials into GitHub.
"""
from bridge import obj,arr,build,summary
import argparse, json, os, tempfile
from pathlib import Path
def pick(x,keys):
    return {k:x[k] for k in keys if k in x}
def assemble(raw):
    a=obj(raw["audit"]); partner=obj(raw["partner"]); auth=obj(raw["authorizations"])
    ac=obj(raw["accounts"]); order_result=obj(raw["orders"])
    cs=[c for c in arr(auth.get("result")) if (obj(c.get("brokerage")).get("name") or "").upper()=="DEGIRO" and c.get("type")=="read" and c.get("disabled") is False and obj(c.get("brokerage")).get("allows_trading") is False]
    if len(cs)!=1 or partner.get("is_personal") is not True or partner.get("can_access_orders") is not True: raise ValueError("no unique verified free read-only source")
    c=cs[0]; selected=[x for x in arr(ac.get("result")) if x.get("brokerage_authorization")==c.get("id") and x.get("is_paper") is False and x.get("account_category")=="INVESTMENT" and isinstance(x.get("id"),str)]
    if len(selected)!=1 or selected[0]["id"]!=raw.get("orderAccountId"): raise ValueError("account scope mismatch")
    if not isinstance(order_result.get("orders"),list): raise ValueError("no successful orders receipt")
    mob=obj(raw.get("mobile")); runs=arr(obj(obj(mob.get("areas")).get("androidReader")).get("runs"))
    # Use latest non-ambiguous recorded revision; older readers are historic only.
    from bridge import time_num
    f=[r for r in runs if time_num(r.get("receivedAt")) is not None and isinstance(r.get("revision"),int) and isinstance(obj(r.get("importAssessment")).get("items"),list)]
    m=max(f,key=lambda x:(time_num(x["receivedAt"]),x["revision"])) if f else {}
    fields=("isin","direction","state","nativeCurrency","source","missing","quoteSourceAt","leverageSourceAt")
    from bridge import TERM_FIELDS
    items=[]
    for x in arr(a.get("items")):
        terms=obj(obj(x.get("fieldRecovery")).get("observations"))
        items.append({**pick(x,fields),"fieldRecovery":{"observations":{k:pick(obj(terms[k]),("value","source","at","reviewedAt","conditionVerified","validityUnconfirmed")) for k in TERM_FIELDS if k in terms}},"sourceObservations":[pick(q,("bid","ask","bidAt","askAt","currency","source","isinBound")) for q in arr(x.get("sourceObservations"))]})
    orders=[]
    for x in arr(order_result["orders"]):
        orders.append({**pick(x,("brokerage_order_id","status","price_currency","order_type","limit_price","stop_price","time_placed","time_executed","execution_price")),"legs":[{**pick(y,("action","total_quantity","filled_quantity","status","execution_price")),"instrument":pick(obj(y.get("instrument")),("isin",))} for y in arr(x.get("legs"))]})
    result={"fetchedAt":raw["assembledAt"],"audit":{**pick(a,("readOnly","status","total","lastCheckedAt","listUploadedAt")),"items":items},
        "handy":{"revision":m.get("revision"),"receivedAt":m.get("receivedAt"),"items":[pick(x,("isin","currency","displayedBid","displayedAsk","displayedKo","displayedLeverage","observedAt","sourceTime","displayedTime")) for x in arr(obj(m.get("importAssessment")).get("items"))]},
        "snaptrade":{"connection":{"broker":"DEGIRO","type":"read","disabled":False,"allowsTrading":False},"personalFree":True,"ordersReadSucceeded":True,"ordersFetchedAt":raw["ordersReceivedAt"],"orders":orders}}
    act=obj(raw.get("activities"))
    if isinstance(act.get("data"),list) and raw.get("activityAccountId")==raw.get("orderAccountId"):
        result["snaptrade"]["activitiesReadSucceeded"]=True
        result["snaptrade"]["activities"]=[{**pick(x,("id","type","trade_date","price","units","external_reference_id")),"currency":obj(x.get("currency")).get("code"),"isin":obj(x.get("instrument")).get("isin") or obj(x.get("symbol")).get("isin")} for x in arr(act["data"])]
    if isinstance(raw.get("agentmailConfirmations"),list):
        # Reuse the original parser from Bob's pinned project root; validate file
        # digests in the host before importing the modules.
        from trade_email_import import parse_confirmation, confirmation_html_text
        from receipt_evidence import parse_agentmail
        result["receipts"]=[v for x in arr(raw["agentmailConfirmations"]) if (v:=parse_agentmail(x,parse_confirmation,confirmation_html_text)) is not None]
    build(result)
    return result
def write_private(path,snap):
    path=Path(path)
    if path.exists():
        from bridge import load_snapshot,replace_snapshot
        replace_snapshot(load_snapshot(path),build(snap))
    if path.is_symlink(): raise ValueError("symlink forbidden")
    fd,tmp=tempfile.mkstemp(prefix=".bob-",dir=path.parent)
    try:
        with os.fdopen(fd,"w") as f: json.dump(snap,f,allow_nan=False);f.flush();os.fsync(f.fileno())
        os.replace(tmp,path)
    finally:
        if os.path.exists(tmp):os.unlink(tmp)
if __name__=="__main__":
    p=argparse.ArgumentParser();p.add_argument("original_results");p.add_argument("private_snapshot");args=p.parse_args()
    inp=Path(args.original_results)
    if inp.stat().st_size>32_000_000: raise ValueError("oversize original input")
    import sys
    sys.path.append(str(Path(__file__).resolve().parent.parent))
    snap=assemble(json.loads(inp.read_text()));write_private(args.private_snapshot,snap)
    print(json.dumps(summary(build(snap)),sort_keys=True))
