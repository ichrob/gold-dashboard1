"""Offline policy and portable schema for the Cloudflare research extension.

Only reconstructible, explicitly approved non-sensitive derived records belong
here. The authoritative source and all original evidence remain unchanged.
No provider calls, credential discovery, AI calls, scheduling or production
writes. A caller must independently establish plan, privacy, quotas and
durable reservations before executing any proposed external operation.
"""
import hashlib
import json
import re

CATALOG_SCHEMA = """CREATE TABLE IF NOT EXISTS bob_derived_catalog_v1 (
    record_id TEXT PRIMARY KEY CHECK(length(record_id)=64),
    kind TEXT NOT NULL CHECK(kind IN ('research-summary','repair-summary','archive-index')),
    schema_version INTEGER NOT NULL CHECK(schema_version=1),
    content_sha256 TEXT NOT NULL CHECK(length(content_sha256)=64),
    summary_json TEXT NOT NULL CHECK(length(summary_json)<=16384)
)"""
CATALOG_INSERT = """INSERT INTO bob_derived_catalog_v1
(record_id, kind, schema_version, content_sha256, summary_json)
VALUES (?, ?, ?, ?, ?) ON CONFLICT(record_id) DO NOTHING"""
CATALOG_GET = """SELECT kind,schema_version,content_sha256,summary_json
FROM bob_derived_catalog_v1 WHERE record_id=?"""

MAX_SUMMARY_BYTES = 16384
MAX_QUEUE_BYTES = 2048
CACHE_TTL_SECONDS = 3600
VECTOR_DIMENSIONS = 1024
KINDS = frozenset(("research-summary", "repair-summary", "archive-index"))
ROUTES = {
    "catalog": "d1", "derived-cache": "kv", "research-job": "queues",
    "repair-embedding": "workers-ai", "repair-retrieval": "vectorize",
    "repair-review": "workers-ai", "bounded-workflow": "workflows",
    "code-regression": "github-actions",
}


def _hash(value):
    return hashlib.sha256(value).hexdigest()


def _canonical(value):
    return json.dumps(value, sort_keys=True, ensure_ascii=True,
                      separators=(",", ":"), allow_nan=False).encode("ascii")


def catalog_record(kind, summary, *, source_verified=False,
                   external_scope_approved=False):
    """Construct a reproducible, immutable derived record, not an upload.

    Only the caller's separately reviewed public/redacted synthetic or
    derived summary is eligible. No automatic privacy classification.
    """
    if source_verified is not True or external_scope_approved is not True:
        raise ValueError("derived-scope-unverified")
    if kind not in KINDS or not isinstance(summary, dict):
        raise ValueError("invalid-derived-record")
    payload = _canonical(summary)
    if not 0 < len(payload) <= MAX_SUMMARY_BYTES:
        raise ValueError("summary-byte-limit")
    checksum = _hash(payload)
    record_id = _hash(_canonical([kind, 1, checksum]))
    return record_id, kind, 1, checksum, payload.decode("ascii")


def job_message(record_id, job_kind):
    """Small queue hint only; producer keeps a durable local outbox."""
    if not isinstance(record_id, str) or not re.fullmatch("[0-9a-f]{64}", record_id):
        raise ValueError("invalid-derived-record-id")
    if job_kind not in ("catalog-refresh", "repair-retrieval", "research-refresh"):
        raise ValueError("invalid-job-kind")
    result = _canonical({"v": 1, "record_id": record_id, "job_kind": job_kind})
    if len(result) > MAX_QUEUE_BYTES:
        raise ValueError("queue-byte-limit")
    return result


def candidate_route(task, *, reconstructible=False, scope_approved=False,
                    provider_ready=False, free_plan_verified=False,
                    quota_reserved=False, synthetic_ci_input=False):
    """Only return candidate dispatch; caller must enforce provider admission."""
    if task == "code-regression":
        if (synthetic_ci_input is True and provider_ready is True
                and free_plan_verified is True and quota_reserved is True):
            return "github-actions"
        return "defer"
    if task == "hyperdrive":
        # Do not expose Render/Aiven or widen their firewall for this project.
        return "defer-private-connection"
    if task not in ROUTES:
        return "defer"
    if not all(v is True for v in (reconstructible, scope_approved, provider_ready,
                                   free_plan_verified, quota_reserved)):
        return "defer"
    return ROUTES[task]
