"""Disabled-by-default bounded startup wrapper; no network on import.

An explicitly supplied unique index ID is reused across restarts. The pilot
retains its index until the startup flag is disabled and ownership reviewed.
A duplicate create cannot write further records. No database changes.
"""
import re
import time

from bob_aiven_opensearch_index_pilot import run_pilot, inspect_retained_index

_ID = re.compile(r"[0-9a-f]{32}\Z")
_EXPIRY = re.compile(r"[0-9]{1,11}\Z")


def run_start_pilot(env, *, now=None, runner=run_pilot):
    if env.get("BOB_OPENSEARCH_SYNTHETIC_PILOT_ENABLED") != "1":
        return {"status": "disabled", "cleanup": "not-needed"}
    if (env.get("BOB_OPENSEARCH_PLAN_CONFIRMED") != "free"
            or env.get("RENDER") != "true"):
        return {"status": "disabled", "cleanup": "not-needed"}
    current = int(time.time()) if now is None else now
    expiry = env.get("BOB_OPENSEARCH_SYNTHETIC_EXPIRES_UNIX", "")
    nonce = env.get("BOB_OPENSEARCH_SYNTHETIC_PILOT_ID", "")
    if (type(current) is not int or not isinstance(expiry, str)
            or not _EXPIRY.fullmatch(expiry)
            or not current < int(expiry) <= current + 900):
        return {"status": "activation-expired-or-invalid", "cleanup": "not-needed"}
    if not isinstance(nonce, str) or not _ID.fullmatch(nonce):
        return {"status": "invalid-pilot-id", "cleanup": "not-needed"}
    try:
        return runner(env, nonce_factory=lambda: nonce, retain_index=True)
    except Exception:
        return {"status": "internal-error", "cleanup": "creation-uncertain"}


def run_start_inspection(env, *, now=None, inspector=inspect_retained_index):
    """Separate bounded read-only inspection, never writes or deletes an index."""
    if (env.get("BOB_OPENSEARCH_SYNTHETIC_INSPECT_ENABLED") != "1"
            or env.get("BOB_OPENSEARCH_SYNTHETIC_PILOT_ENABLED") != "0"
            or env.get("BOB_OPENSEARCH_PLAN_CONFIRMED") != "free"
            or env.get("RENDER") != "true"):
        return "disabled"
    current = int(time.time()) if now is None else now
    expiry = env.get("BOB_OPENSEARCH_SYNTHETIC_INSPECT_EXPIRES_UNIX", "")
    nonce = env.get("BOB_OPENSEARCH_SYNTHETIC_PILOT_ID", "")
    if (type(current) is not int or not isinstance(expiry, str)
            or not _EXPIRY.fullmatch(expiry)
            or not current < int(expiry) <= current + 900):
        return "activation-expired-or-invalid"
    if not isinstance(nonce, str) or not _ID.fullmatch(nonce):
        return "invalid-pilot-id"
    try:
        result = inspector(env)
        return result if result in (
            "disabled", "invalid-pilot-id", "invalid-configuration", "not-found",
            "ownership-not-confirmed", "contents-not-confirmed",
            "synthetic-contents-confirmed", "inspection-not-confirmed",
        ) else "inspection-not-confirmed"
    except Exception:
        return "inspection-not-confirmed"
