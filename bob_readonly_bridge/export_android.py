"""Export an aggregate V3 observation for private, explicit Android import.

No broker identifiers, product IDs, prices, credentials, commands, or network I/O.
Use an original V3 snapshot via the existing authorized host; do not manufacture
a receipt for missing data or label an imported receipt authenticated.
"""
from datetime import datetime
import argparse, os, tempfile
from pathlib import Path
from bridge import load_snapshot,time_num
from monitor import health

SCHEMA="BOB-READONLY-MONITOR/3"
PRODUCT=("EXCLUDED_OR_TERMINATED","CONFLICT","CURRENCY_MISSING","NO_TIMESTAMPED_REFERENCE_PAIR","FRESH_REFERENCE_ONLY","STALE_OR_FUTURE_REFERENCE_ONLY")
ORDER=("REPORTED_EXECUTED","REPORTED_PARTIAL","REPORTED_TERMINAL","REPORTED_OPEN","UNKNOWN")

def render(h):
    if h.get("monitorSchema")!="bob-readonly-monitor-v3" or h.get("scope")!="READ_ONLY_OBSERVATIONS" or h.get("canSubmitOrder") is not False or h.get("brokerExecutionVerified")!=0 or h.get("productsBrokerExecutableProven")!=0 or h.get("realOrdersCreated")!=0 or h.get("providerStateFreshnessVerified") is not False:
        raise ValueError("not an observation-only V3 result")
    times=[time_num(h.get(k)) for k in ("checkedAt","snapshotAt","productAuditAt","orderReadAt")]
    if any(t is None or t<=0 for t in times) or not (times[2]<=times[1]<=times[0] and times[3]<=times[1]):
        raise ValueError("missing, future or inconsistent timestamps")
    p,o=h["productReferenceStates"],h["reportedOrderCategories"]
    if set(p)-set(PRODUCT) or set(o)-set(ORDER): raise ValueError("unexpected categories")
    def count(d,k):
        v=d.get(k,0)
        if type(v) is not int or not 0<=v<=1000: raise ValueError("invalid count")
        return v
    products=[count(p,k) for k in PRODUCT]
    orders=[count(o,k) for k in ORDER]
    warnings=h["orderEvidenceWarnings"]
    if any(type(x) is not int or not 0<=x<=1000 for x in warnings.values()) or sum(products)>1000 or sum(orders)>1000 or sum(warnings.values())>10000:raise ValueError("invalid aggregate")
    return "\n".join([SCHEMA,"scope=READ_ONLY_OBSERVATIONS",
        *[k+"="+str(int(t*1000)) for k,t in zip(("checkedAtMs","snapshotAtMs","auditAtMs","orderReadAtMs"),times)],
        *[k+"="+str(v) for k,v in zip(PRODUCT,products)],
        *[k+"="+str(v) for k,v in zip(ORDER,orders)],
        "warningCount="+str(sum(warnings.values())),"brokerExecutionVerified=0","brokerExecutableProducts=0","realOrdersCreated=0","canSubmitOrder=false","providerFreshnessVerified=false",""]) 

def export(s,path):
    data=render(health(s))
    path=Path(path)
    if path.is_symlink():raise ValueError("symlink not allowed")
    fd,tmp=tempfile.mkstemp(prefix=".bob-v3-",dir=path.parent)
    try:
        with os.fdopen(fd,"w",encoding="ascii",newline="") as f:f.write(data);f.flush();os.fsync(f.fileno())
        os.replace(tmp,path)
    finally:
        if os.path.exists(tmp):os.unlink(tmp)

if __name__=="__main__":
    p=argparse.ArgumentParser();p.add_argument("snapshot");p.add_argument("private_receipt");a=p.parse_args();export(load_snapshot(a.snapshot),a.private_receipt)
