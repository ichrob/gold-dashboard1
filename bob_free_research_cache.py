"""Opt-in cache foundation for disposable, non-authoritative research summaries.

No automatic activation, background work, local cache or production call sites.
Callers must never supply confidential data, live signals or trading decisions.
"""
import hashlib
import json
import re

MAX_VALUE_BYTES = 16 * 1024
TTL_SECONDS = 60
_NAMESPACE = "bob:research-summary:v1:"
_HEX = re.compile(r"[0-9a-f]{64}\Z")
_VERSION = re.compile(r"[a-zA-Z0-9_.-]{1,64}\Z")


def cache_key(input_digest: str, algorithm_version: str) -> str:
    """Only use a digest of immutable, non-sensitive inputs and code version."""
    if not isinstance(input_digest, str) or not _HEX.fullmatch(input_digest):
        raise ValueError("invalid input digest")
    if not isinstance(algorithm_version, str) or not _VERSION.fullmatch(algorithm_version):
        raise ValueError("invalid algorithm version")
    return _NAMESPACE + hashlib.sha256(
        (input_digest + ":" + algorithm_version).encode("ascii")
    ).hexdigest()


class ResearchSummaryCache:
    """An explicitly injected bounded-time Redis-compatible client, or None.

    The future runtime factory must restrict connection to the private Render
    service, with short connect/read timeouts and no automatic retries.
    A cache miss or outage always uses the original computation path.
    Cache output is non-authoritative; caller must validate its exact schema.
    """

    def __init__(self, client=None):
        self._client = client

    def get(self, input_digest, algorithm_version):
        key = cache_key(input_digest, algorithm_version)
        if self._client is None:
            return None
        try:
            raw = self._client.getrange(key, 0, MAX_VALUE_BYTES)
            if not isinstance(raw, bytes) or not raw or len(raw) > MAX_VALUE_BYTES:
                return None
            value = json.loads(raw)
            if not isinstance(value, dict) or set(value) != {"key", "summary"}:
                return None
            if value["key"] != key or not isinstance(value["summary"], dict):
                return None
            # Reject non-finite JSON values and malformed encodings.
            json.dumps(value, allow_nan=False)
            return value["summary"]
        except Exception:
            # Provider failure or malformed cached data is a miss, not a
            # reason to stop the underlying research computation.
            return None

    def put(self, input_digest, algorithm_version, summary):
        key = cache_key(input_digest, algorithm_version)
        if self._client is None or not isinstance(summary, dict):
            return False
        try:
            raw = json.dumps({"key": key, "summary": summary},
                             allow_nan=False, separators=(",", ":")).encode("utf-8")
            if len(raw) > MAX_VALUE_BYTES:
                return False
            return self._client.set(key, raw, ex=TTL_SECONDS) is True
        except Exception:
            return False
