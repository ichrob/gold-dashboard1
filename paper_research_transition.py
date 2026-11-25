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
