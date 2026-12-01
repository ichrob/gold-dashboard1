"""Public-safe repair knowledge projection; never infer recovery from CI or issue closure.

No raw issue body, diagnostics, secrets, product values, or operator text is
exported. Only explicitly reviewed fixed procedure templates and independently
verified recovery evidence can become a non-authoritative catalog record.
No network or automatic repair execution.
"""
import re
from datetime import datetime, timedelta
from cloudflare_research_extension import catalog_record

# Fixed general procedures, not claims that a particular incident is resolved.
PROCEDURES = {
    "scanner-unreachable": ("availability-check-v1",
        "Check service availability, deployment state and resource limits. Confirm recovery with an independent health check."),
    "push-unreachable": ("availability-check-v1",
        "Check service availability, deployment state and resource limits. Confirm recovery with an independent health check."),
    "push-unhealthy": ("database-health-v1",
        "Check service health and database connectivity. Confirm the affected health check after correction."),
    "cloudflare-worker-error": ("worker-runtime-v1",
        "Check the failing worker version and runtime error category. Confirm the corrected operation with a controlled runtime test."),
    "ci-main-failed": ("regression-check-v1",
        "Identify the failed regression check. Reproduce it and confirm the corrected commit passes the same check."),
}

def project(code, procedure_id, *, evidence, now, scope_approved=False):
    """Return a catalog candidate or None. Evidence is independently verified
    by a caller; this projection cannot itself attest provider recovery."""
    if scope_approved is not True or type(code) is not str or code not in PROCEDURES:
        return None
    ident, procedure = PROCEDURES[code]
    if procedure_id != ident or type(evidence) is not dict:
        return None
    if evidence.get("runtime_recovery_verified") is not True or evidence.get("procedure_reviewed") is not True:
        return None
    if evidence.get("code") != code or evidence.get("procedure_id") != ident:
        return None
    # Source digest identifies the verified evidence locally, not externally.
    # Never transmit it, issue text, issue number or original timestamps.
    digest=evidence.get("source_digest")
    if type(digest) is not str or not re.fullmatch("[0-9a-f]{64}",digest):
        return None
    observed=evidence.get("observed_at")
    if not isinstance(now,datetime) or not isinstance(observed,datetime) or now.utcoffset() is None or observed.utcoffset() is None:
        return None
    if not timedelta(0)<=now-observed<=timedelta(days=7):
        return None
    summary={"code":code,"procedureId":ident,"procedure":procedure,
             "reviewed":True,"synthetic":False,"scope":"non-authoritative-repair-hint"}
    record=catalog_record("repair-summary",summary,source_verified=True,external_scope_approved=True)
    return {"record":record,"summary":summary,"embeddingText":procedure,
            "automaticRepairPermitted":False,"deletionPermitted":False}
