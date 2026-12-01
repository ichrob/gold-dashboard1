"""Bounded external repair-memory search. No automatic provider calls.

Only approved, non-sensitive, regenerable repair summaries; no credentials,
trade data, raw logs, or instruction execution. Results are untrusted hints.
The caller supplies actual durable account-wide budget reservations and
validated transports; an empty/missing index is never a verified search.
"""
import math
import re

MODEL="@cf/baai/bge-large-en-v1.5"
DIMENSIONS=1024
INDEX="bob-repair-knowledge-v1"
MAX_TEXT_BYTES=1024
TOP_K=3
NAMESPACE="reviewed-repair-v1"
MAX_PILOT_VECTORS=1000

def _vector(values):
    return (isinstance(values,list) and len(values)==DIMENSIONS and
            all(type(n) in (int,float) and math.isfinite(n) for n in values)
            and any(n!=0 for n in values))

def retrieve(summary,request_id,*,embed,query,reserve,visible_vectors,
             scope_approved=False,free_plan_verified=False,
             inventory_verified=False,namespace_verified=False):
    if not all(flag is True for flag in (scope_approved,free_plan_verified,
                                          inventory_verified,namespace_verified)):
        return {"status":"deferred-unverified","hints":[]}
    if (not isinstance(summary,str) or not 0<len(summary.encode("utf-8"))<=MAX_TEXT_BYTES
            or not isinstance(request_id,str) or not re.fullmatch("[a-zA-Z0-9_-]{1,80}",request_id)
            or type(visible_vectors) is not int or not 1<=visible_vectors<=MAX_PILOT_VECTORS):
        return {"status":"invalid-request","hints":[]}
    # Reservation must cover actual model input, including wrapper overhead.
    # No guessed neuron conversion or zero-cost assumption here.
    try:
        if reserve(request_id+"-embed",kind="embedding",model=MODEL,
                   max_input_bytes=MAX_TEXT_BYTES)!="reserved":
            return {"status":"embedding-budget-denied","hints":[]}
        values=embed(MODEL,summary)
        if not _vector(values):
            return {"status":"embedding-unverified","hints":[]}
        # Conservative full-index allowance plus query dimension overhead;
        # caller also reconciles account-wide mutation and query counters.
        if reserve(request_id+"-query",kind="vector-query",index=INDEX,
                   queried_dimensions=(visible_vectors+1)*DIMENSIONS)!="reserved":
            return {"status":"query-budget-denied","hints":[]}
        matches=query(INDEX,NAMESPACE,values,min(TOP_K,visible_vectors))
    except Exception:
        return {"status":"provider-unconfirmed-no-retry","hints":[]}
    if not isinstance(matches,list) or len(matches)>min(TOP_K,visible_vectors):
        return {"status":"search-unverified","hints":[]}
    hints=[]
    for match in matches:
        if not isinstance(match,dict):
            return {"status":"search-unverified","hints":[]}
        ident=match.get("id")
        score=match.get("score")
        metadata=match.get("metadata")
        if (not isinstance(ident,str) or not re.fullmatch("[0-9a-f]{64}",ident)
                or type(score) not in (int,float) or not math.isfinite(score)
                or not isinstance(metadata,dict) or metadata.get("reviewed") is not True
                or metadata.get("synthetic") is not False
                or metadata.get("namespace")!=NAMESPACE):
            return {"status":"search-unverified","hints":[]}
        # Return identifiers and scores only. Resolve reviewed records through
        # a separately authenticated catalog, not provider-supplied commands.
        hints.append({"recordId":ident,"score":score})
    if len({h["recordId"] for h in hints})!=len(hints):
        return {"status":"search-unverified","hints":[]}
    return {"status":"retrieved" if hints else "no-match","hints":hints,
            "authoritative":False,"automaticRepairPermitted":False}
