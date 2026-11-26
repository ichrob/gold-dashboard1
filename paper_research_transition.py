"""Entry-only drain contract for the regular virtual paper portfolios.

This module has no write, order, deployment or receipt issuance capability.
A future private migration must verify and persist the receipt under the
same ledger lock. Shape checks are not proof of actual archive restoration.
"""
import math
import os
import re

VERSION="paper-research-drain-v1"
FLAG="BOB_LEGACY_PAPER_DRAIN_ENABLED"
# Only older regular cohorts; unique current forward studies are excluded.
CANDIDATES=frozenset(("trend800nov","normal1000nov","ema3000nov","noema5000nov"))
DIGEST=re.compile(r"[0-9a-f]{64}")


def no_new_entries(control, policy, now):
    """Never affect non-target ledgers; retain their normal exit path."""
    if os.environ.get(FLAG)!="1" or not isinstance(policy,dict):
        return False
    profile=policy.get("id")
    if profile not in CANDIDATES or control.get("portfolio")!=profile:
        return False
    record=control.get("researchTransition")
    if not isinstance(record,dict):
        return False
    at=record.get("approvedAt")
    if (type(at) not in (int,float) or not math.isfinite(at)
            or not 0<at<=now):
        return False
    if record.get("version")!=VERSION or record.get("profile")!=profile:
        return False
    if record.get("state")!="no_new_entries":
        return False
    # All three identifiers are references to external verified receipts.
    # This evaluator cannot issue or verify those underlying receipts.
    if not all(isinstance(record.get(k),str) and DIGEST.fullmatch(record[k])
               for k in ("archiveReceiptSha256","equivalenceReceiptSha256",
                         "ownerApprovalSha256")):
        return False
    return True


# These seven campaigns are already completed in production. This optimization
# is independent of the opt-in drain of still-running campaigns.
COMPLETED_LEGACY=frozenset(("conservative","balanced","offensive","early100",
                            "trend800","early1000oct","normal1000oct"))


def completed_candidate(control,policy,now):
    """Only an unchanged, already-ended campaign is eligible for no-op reads."""
    if not isinstance(control,dict) or not isinstance(policy,dict):
        return False
    profile=policy.get("id")
    if (profile not in COMPLETED_LEGACY or control.get("portfolio")!=profile
            or control.get("status")!="completed" or control.get("enabled") is not True
            or control.get("activeCase") is not None):
        return False
    end=control.get("retiredAt") or policy.get("campaign_end")
    values=(end,control.get("endAt"),control.get("startAt"),control.get("checkedAt"),now)
    if not all(type(v) in (int,float) and math.isfinite(v) and v>0 for v in values):
        return False
    return end==control["endAt"] and control["startAt"]<=end<=control["checkedAt"]<=now


def no_unsettled_case(conn,table="bob_paper_cases"):
    # Callers use the literal generic table in a ledger or code-owned
    # portfolio table names. A SQL failure is not evidence of settlement.
    return conn.execute(f"SELECT 1 FROM {table} WHERE closed_at IS NULL LIMIT 1").fetchone() is None
