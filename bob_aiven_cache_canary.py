"""One opt-in startup canary for the already provisioned Free Aiven Valkey.

Only random, short-lived synthetic counts are written. No real research data.
No endpoint, credential, raw exception or cache content is logged.
"""
import secrets

from bob_aiven_cache_factory import create_aiven_aggregate_cache
from bob_free_research_cache import TTL_SECONDS, cache_key


def probe(env, factory=create_aiven_aggregate_cache, digest_factory=None):
    if (env.get("BOB_AIVEN_CACHE_PROBE_ON_START") != "1"
            or env.get("BOB_AIVEN_CACHE_PILOT_ENABLED") != "1"
            or env.get("BOB_AIVEN_CACHE_PLAN_CONFIRMED") != "free"
            or env.get("RENDER") != "true"):
        return "disabled"
    cache = None
    try:
        cache = factory(env)
        digest = (digest_factory or (lambda: secrets.token_hex(32)))()
        version = "synthetic-canary-v1"
        sample = {"total": 3, "complete": 2, "incomplete": 1}
        if not cache.put(digest, version, sample):
            return "write-not-confirmed"
        if cache.get(digest, version) != sample:
            return "read-not-confirmed"
        ttl = cache.remaining_ttl(digest, version)
        if type(ttl) is not int or not 0 < ttl <= TTL_SECONDS:
            return "ttl-not-confirmed"
        return "synthetic-roundtrip-confirmed"
    except Exception:
        return "internal-error"
    finally:
        if cache is not None:
            try:
                cache.close()
            except Exception:
                pass
