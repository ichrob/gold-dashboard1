"""Optional Render private-network cache factory. No network on import."""
import re

from bob_free_research_cache import ResearchSummaryCache

_RESOURCE_ID = re.compile(r"red-[a-z0-9]{12,40}\Z")


def _build_client(host):
    import redis
    from redis.backoff import NoBackoff
    from redis.retry import Retry

    return redis.Redis(
        host=host, port=6379, db=0, protocol=2,
        decode_responses=False,
        socket_connect_timeout=0.25, socket_timeout=0.25,
        max_connections=2, retry=Retry(NoBackoff(), 0),
        health_check_interval=0,
    )


def create_research_cache(env):
    """Default off. Only an explicitly selected internal Render resource.

    No arbitrary URL, public endpoint, credential or query parameter accepted.
    This factory does not connect until the first cache operation.
    """
    if env.get("BOB_RESEARCH_CACHE_ENABLED") != "1" or env.get("RENDER") != "true":
        return ResearchSummaryCache()
    host = env.get("BOB_RESEARCH_CACHE_RESOURCE_ID")
    url = env.get("BOB_RESEARCH_CACHE_INTERNAL_URL")
    if not isinstance(host, str) or not _RESOURCE_ID.fullmatch(host):
        return ResearchSummaryCache()
    if url != f"redis://{host}:6379":
        return ResearchSummaryCache()
    try:
        return ResearchSummaryCache(_build_client(host))
    except Exception:
        return ResearchSummaryCache()
