"""Bounded D1 catalog adapter. Not wired into live workers.

The caller must verify current plan, dedicated private database and scope,
and reserve conservative account-wide row and request budgets durably.
No automatic retries, schema creation, source deletion or external fallback.
"""
import json
import re
import urllib.error
import urllib.request
import uuid

from cloudflare_research_extension import CATALOG_INSERT, CATALOG_GET, catalog_record

MAX_RESPONSE_BYTES = 128 * 1024


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


class D1CatalogTransport:
    """Only parameterized, fixed statements on a single explicitly chosen DB."""

    def __init__(self, account_id, database_id, token):
        if not isinstance(account_id, str) or not re.fullmatch("[0-9a-f]{32}", account_id):
            raise ValueError("invalid-account")
        try:
            database_id = str(uuid.UUID(database_id))
        except (ValueError, TypeError, AttributeError):
            raise ValueError("invalid-database") from None
        if not isinstance(token, str) or not re.fullmatch(r"[A-Za-z0-9_-]{16,256}", token):
            raise ValueError("invalid-token")
        self._url = ("https://api.cloudflare.com/client/v4/accounts/"
                     + account_id + "/d1/database/" + database_id + "/query")
        self._token = token

    def __call__(self, sql, params):
        if sql not in (CATALOG_INSERT, CATALOG_GET):
            raise ValueError("query-not-allowed")
        data = json.dumps({"sql": sql, "params": [str(x) for x in params]},
                          separators=(",", ":")).encode()
        req = urllib.request.Request(self._url, data=data, method="POST", headers={
            "Authorization": "Bearer " + self._token,
            "Content-Type": "application/json",
        })
        try:
            with urllib.request.build_opener(_NoRedirect()).open(req, timeout=15) as response:
                raw = response.read(MAX_RESPONSE_BYTES + 1)
            if len(raw) > MAX_RESPONSE_BYTES:
                raise ValueError("response-too-large")
            envelope = json.loads(raw)
            rows = envelope.get("result")
            if envelope.get("success") is not True or not isinstance(rows, list) or len(rows) != 1:
                raise ValueError("invalid-envelope")
            result = rows[0]
            if result.get("success") is not True:
                raise ValueError("query-not-confirmed")
            return result
        except Exception:
            raise RuntimeError("d1-request-unconfirmed") from None


def publish_summary(kind, summary, reservation_id, *, query, reserve,
                    source_verified=False, external_scope_approved=False,
                    private_catalog_verified=False):
    """Insert immutable derived record then verify exact remote readback.

    The reservation is consumed before either request. Even on ambiguous
    failure no retry or refund occurs here. A catalog receipt is not a backup.
    """
    if private_catalog_verified is not True:
        raise ValueError("private-catalog-unverified")
    if not isinstance(reservation_id, str) or not re.fullmatch(r"[A-Za-z0-9_-]{1,96}", reservation_id):
        raise ValueError("invalid-reservation-id")
    record = catalog_record(kind, summary, source_verified=source_verified,
                            external_scope_approved=external_scope_approved)
    if reserve(reservation_id, requests=2, rows_read=8, rows_written=8,
               storage_bytes=len(record[4].encode()) + 1024) != "reserved":
        raise ValueError("catalog-budget-reservation-denied")
    written = query(CATALOG_INSERT, record)
    if not isinstance(written, dict) or written.get("success") is not True:
        raise RuntimeError("catalog-write-unconfirmed")
    result = query(CATALOG_GET, (record[0],))
    expected = dict(zip(("kind", "schema_version", "content_sha256", "summary_json"),
                        record[1:]))
    if (not isinstance(result, dict) or result.get("success") is not True
            or result.get("results") != [expected]):
        raise ValueError("catalog-readback-mismatch")
    return {"recordId": record[0], "readbackVerified": True,
            "backupVerified": False, "deletionPermitted": False}
