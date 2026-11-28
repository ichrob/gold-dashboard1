"""Workload-specific external resource admission for Bob.

Advisory routing only: no credentials, provisioning, scheduling, provider
calls, market decisions, or deletion. The existing R2/D1/Queue and Aiven
owners retain their concrete dispatch and durable budget authority.
"""
from dataclasses import dataclass
from datetime import datetime,timedelta
import re

# Each workload gets exactly one preferred role; no duplicate service writes.
ROLES={
    "archived-evidence":"r2",
    "derived-catalog":"d1",
    "repair-search":"opensearch",
    "repair-semantic-search":"vectorize",
    "reusable-research-aggregate":"valkey",
    "derived-research-job":"queues",
    "bounded-waiting-workflow":"workflows",
    "approved-public-browser-check":"browser-run",
    "redacted-repair-review":"workers-ai",
    "external-research-sql":"aiven-postgres",
    "cloudflare-research-sql-pool":"hyperdrive",
}
# Hyperdrive is only for a Cloudflare Worker caller, not a direct Render
# pooling solution; no firewall widening or production DB credentials.
LOCAL_ONLY=frozenset(("live-market","trade-monitoring","order","authentication",
                      "authoritative-replay","primary-database","private-browser-session"))
MAX_EVIDENCE_AGE=timedelta(minutes=5)

@dataclass(frozen=True)
class Evidence:
    provider:str
    observed_at:datetime
    resource_verified:bool
    free_plan_verified:bool
    scope_approved:bool
    quota_reserved:bool
    original_retained:bool
    provider_terms_approved:bool
    # Set only after independently measured same-input comparison.
    measured_benefit:bool
    private_origin_verified:bool=False

def decide(workload,evidence,now,*,source_digest=None,regenerable=False,
           synthetic=False,caller="render"):
    """Return candidate or explicit local/defer reason; never execute it."""
    if workload in LOCAL_ONLY:
        return {"destination":"render","reason":"authoritative-or-sensitive"}
    provider=ROLES.get(workload)
    if provider is None:
        return {"destination":"render","reason":"unknown-workload"}
    if workload=="cloudflare-research-sql-pool" and caller!="cloudflare-worker":
        return {"destination":"render","reason":"hyperdrive-worker-only"}
    if not isinstance(evidence,Evidence) or evidence.provider!=provider:
        return {"destination":"render","reason":"provider-unverified"}
    if not isinstance(now,datetime) or not isinstance(evidence.observed_at,datetime) or now.utcoffset() is None or evidence.observed_at.utcoffset() is None or not timedelta(0)<=now-evidence.observed_at<=MAX_EVIDENCE_AGE:
        return {"destination":"render","reason":"evidence-stale"}
    for flag in ("resource_verified","free_plan_verified","scope_approved",
                 "quota_reserved","original_retained","provider_terms_approved"):
        if getattr(evidence,flag) is not True:
            return {"destination":"render","reason":flag+"-missing"}
    if workload=="cloudflare-research-sql-pool" and evidence.private_origin_verified is not True:
        return {"destination":"render","reason":"private-origin-unverified"}
    if not isinstance(source_digest,str) or not re.fullmatch("[0-9a-f]{64}",source_digest):
        return {"destination":"render","reason":"source-digest-missing"}
    if regenerable is not True and synthetic is not True:
        return {"destination":"render","reason":"not-regenerable"}
    if synthetic is True:
        return {"destination":provider,"reason":"synthetic-pilot-candidate",
                "authoritative":False,"deletionPermitted":False}
    if evidence.measured_benefit is not True:
        return {"destination":"render","reason":"benefit-not-measured"}
    return {"destination":provider,"reason":"measured-offload-candidate",
            "authoritative":False,"deletionPermitted":False}
