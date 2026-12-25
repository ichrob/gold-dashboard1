"""Strict read-only DEGIRO confirmation correlation. Does not authenticate mail or execute."""
import hashlib,re
from datetime import datetime
from email.utils import parseaddr

def parse_agentmail(message, parse_confirmation, confirmation_html_text):
    """Use Bob's existing pinned parser; never treat sender header as DKIM proof."""
    if not isinstance(message,dict) or "received" not in message.get("labels",[]): return None
    sender=parseaddr(message.get("from",""))[1]
    if sender.rsplit("@",1)[-1].lower()!="degiro.com": return None
    subject=message.get("subject","")
    if not isinstance(subject,str) or not re.match(r"^DEGIRO\s*[-–]\s*Transaktionsbestätigung:",subject,re.I): return None
    html=message.get("extractedHtml") or message.get("html")
    if not isinstance(html,str) or len(html)>200000: return None
    parsed=parse_confirmation(subject,confirmation_html_text(html))
    if parsed.get("status")!="pending-review" or parsed.get("sourceKind")!="DEGIRO-execution-PDF": return None
    return {"source":"AGENTMAIL_DEGIRO_CONFIRMATION_HTML","reviewStatus":"PENDING_REVIEW",
        "senderDomainObserved":"degiro.com","senderAuthenticated":False,"receivedAt":message.get("timestamp"),
        "orderIdDigest":parsed.get("orderIdDigest"),"isin":parsed.get("isin"),"currency":"EUR","side":parsed.get("side"),
        "quantity":parsed.get("quantity"),"executionPrice":parsed.get("priceEur"),
        "executedLocal":parsed.get("executedLocal"),"timezoneConfirmed":False}
def enrich(orders,receipts):
    # Import validators lazily, avoiding module initialization cycles.
    from bridge import arr, obj, isin, currency, money, stamp
    rs={}
    for raw in arr(receipts):
        r=obj(raw); d=r.get("orderIdDigest")
        if not isinstance(d,str) or not re.fullmatch(r"[0-9a-f]{64}",d): continue
        rs.setdefault(d,[]).append(r)
    for o in orders:
        o["receiptEvidence"]={"state":"NO_MATCHING_RECEIPT","independentExecutionVerified":False}
        ref=o["brokerOrderRef"]
        if not re.fullmatch(r"[0-9a-fA-F]{8}(?:-[0-9a-fA-F]{4}){3}-[0-9a-fA-F]{12}",ref): continue
        found=rs.get(hashlib.sha256(ref.lower().encode("ascii")).hexdigest(),[])
        if len(found)!=1:
            if len(found)>1:o["receiptEvidence"]["state"]="AMBIGUOUS_RECEIPTS"
            continue
        r=found[0]; l=o["legs"][0] if len(o["legs"])==1 else {}
        i=isin(r.get("isin"));c=currency(r.get("currency"));qty=money(r.get("quantity"));price=money(r.get("executionPrice"))
        received=stamp(r.get("receivedAt"))
        try: local=datetime.strptime(r.get("executedLocal",""),"%d.%m.%Y %H:%M:%S")
        except (ValueError,TypeError):local=None
        if (r.get("source")!="AGENTMAIL_DEGIRO_CONFIRMATION_HTML" or r.get("reviewStatus")!="PENDING_REVIEW"
            or r.get("senderDomainObserved")!="degiro.com" or r.get("senderAuthenticated") is not False
            or r.get("timezoneConfirmed") is not False or not all((i,c,qty,price,received,local))):
            o["receiptEvidence"]["state"]="INVALID_RECEIPT";continue
        conflicts=[]
        if o["reportedStatus"]!="EXECUTED":conflicts.append("status")
        if not l:conflicts.append("single_leg")
        if l.get("side") not in ("BUY","SELL") or l.get("side")!=r.get("side"):conflicts.append("side")
        if l.get("quantity")!=qty:conflicts.append("quantity")
        for k,actual,want in (("isin",l.get("isin"),i),("currency",o.get("currency"),c),
                ("filled_quantity",l.get("filledQuantity"),qty),("order_execution_price",o.get("executionPrice"),price),
                ("leg_execution_price",l.get("executionPrice"),price)):
            if actual is not None and actual!=want:conflicts.append(k)
        # No timezone inference; compare calendar-day plausibility only.
        provider=stamp(o.get("executionAt"))
        if provider and abs((datetime.fromisoformat(provider).date()-local.date()).days)>1:conflicts.append("execution_date")
        if conflicts:
            o["receiptEvidence"]={"state":"RECEIPT_CONFLICT","conflicts":conflicts,"independentExecutionVerified":False};continue
        o["receiptEvidence"]={"state":"EXACT_REF_SIDE_QTY_RECEIPT_PENDING_AUTH",
            "isin":i,"currency":c,"quantity":qty,"side":r["side"],"receiptExecutionPrice":price,
            "receiptExecutedLocal":r["executedLocal"],"receiptReceivedAt":received,
            "source":r["source"],"senderAuthenticated":False,"timezoneConfirmed":False,
            "providerExecutionAt":provider,"independentExecutionVerified":False}
    return orders
