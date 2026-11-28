"""Aiven Free Valkey pilot adapter: no provisioning or network on import.

Only fixed, synthetic or non-confidential aggregate counts are accepted.
Never use the backup PostgreSQL credentials or a trading/source-data path.
"""
import re
from urllib.parse import urlsplit, unquote

from bob_free_research_cache import ResearchSummaryCache, cache_key

_HOST = re.compile(r"(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+aivencloud\.com\Z")
_FIELDS = {"total", "complete", "incomplete"}


def _valid_summary(value):
    return (
        isinstance(value, dict)
        and set(value) == _FIELDS
        and all(type(v) is int and 0 <= v <= 1_000_000_000 for v in value.values())
        and value["total"] == value["complete"] + value["incomplete"]
    )


class AggregateCache(ResearchSummaryCache):
    """Reject all fields outside a fixed numeric count schema."""

    def get(self, input_digest, algorithm_version):
        value = super().get(input_digest, algorithm_version)
        return value if _valid_summary(value) else None

    def put(self, input_digest, algorithm_version, summary):
        if not _valid_summary(summary):
            return False
        return super().put(input_digest, algorithm_version, summary)


    def remaining_ttl(self, input_digest, algorithm_version):
        if self._client is None:
            return None
        try:
            return self._client.ttl(cache_key(input_digest, algorithm_version))
        except Exception:
            return None

    def close(self):
        if self._client is not None:
            try:
                self._client.close()
            finally:
                self._client = None


def _build_client(host, port, username, password):
    import redis
    from redis.backoff import NoBackoff
    from redis.retry import Retry

    return redis.Redis(
        host=host, port=port, username=username, password=password,
        ssl=True, ssl_cert_reqs="required", ssl_check_hostname=True,
        db=0, protocol=2, decode_responses=False,
        socket_connect_timeout=1.0, socket_timeout=0.5,
        max_connections=2, retry=Retry(NoBackoff(), 0),
        health_check_interval=0,
    )


def create_aiven_aggregate_cache(env):
    """Default off; a documented Free-plan confirmation is a prerequisite.

    The environment declaration is NOT independent tariff verification.
    The caller must verify the actual provider plan before opting in.
    TLS certificate and hostname verification are mandatory.
    """
    if (env.get("BOB_AIVEN_CACHE_PILOT_ENABLED") != "1"
            or env.get("BOB_AIVEN_CACHE_PLAN_CONFIRMED") != "free"
            or env.get("RENDER") != "true"):
        return AggregateCache()
    expected = env.get("BOB_AIVEN_CACHE_HOST")
    uri = env.get("BOB_AIVEN_CACHE_URI")
    if not isinstance(expected, str) or not _HOST.fullmatch(expected):
        return AggregateCache()
    if not isinstance(uri, str) or len(uri) > 2048:
        return AggregateCache()
    if any(ord(c) < 33 or ord(c) == 127 for c in uri):
        return AggregateCache()
    try:
        parsed = urlsplit(uri)
        if (parsed.scheme not in {"valkeys", "rediss"}
                or parsed.hostname != expected or parsed.port is None
                or not 1 <= parsed.port <= 65535
                or parsed.path not in {"", "/", "/0"}
                or parsed.query or parsed.fragment
                or not parsed.username or not parsed.password):
            return AggregateCache()
        username = unquote(parsed.username, errors="strict")
        password = unquote(parsed.password, errors="strict")
        if not username or not password:
            return AggregateCache()
        if any(ord(c) < 32 or ord(c) == 127 for c in username + password):
            return AggregateCache()
        return AggregateCache(_build_client(expected, parsed.port, username, password))
    except Exception:
        # Do not log the service URI or exception; it may contain credentials.
        return AggregateCache()
