"""Isolated OpenSearch functionality pilot. No automatic runtime activation.

Writes three fixed artificial research counters into a new random index.
No original market, personal, product, diagnostic or trading data.
Only exact acknowledged pilot index is eligible for cleanup.
"""
import base64
import json
import re
import secrets
from urllib.parse import unquote, urlsplit

from bob_aiven_opensearch_probe import _HOST, _connection

_SAMPLE = [
    {"kind": "synthetic", "family": "alpha", "count": 2},
    {"kind": "synthetic", "family": "alpha", "count": 3},
    {"kind": "synthetic", "family": "beta", "count": 7},
]
_LIMIT = 16384
_NONCE = re.compile(r"[0-9a-f]{32}\Z")


def _config(env):
    host = env.get("BOB_OPENSEARCH_HOST")
    uri = env.get("BOB_OPENSEARCH_URI")
    if not isinstance(host, str) or not _HOST.fullmatch(host):
        return None
    if (not isinstance(uri, str) or len(uri) > 2048
            or any(ord(c) < 33 or ord(c) == 127 for c in uri)):
        return None
    try:
        p = urlsplit(uri)
        if (p.scheme != "https" or p.hostname != host
                or p.port is None or not 1 <= p.port <= 65535
                or p.path not in ("", "/") or p.query or p.fragment
                or not p.username or not p.password):
            return None
        user = unquote(p.username, errors="strict")
        password = unquote(p.password, errors="strict")
        if (not user or not password or ":" in user
                or any(ord(c) < 32 or ord(c) == 127 for c in user + password)):
            return None
        auth = base64.b64encode((user + ":" + password).encode()).decode("ascii")
        return host, p.port, "Basic " + auth
    except Exception:
        return None


def run_pilot(env, connection_factory=_connection, nonce_factory=None, *, retain_index=False):
    if (env.get("BOB_OPENSEARCH_SYNTHETIC_PILOT_ENABLED") != "1"
            or env.get("BOB_OPENSEARCH_PLAN_CONFIRMED") != "free"
            or env.get("RENDER") != "true"):
        return {"status": "disabled", "cleanup": "not-needed"}
    cfg = _config(env)
    if cfg is None:
        return {"status": "invalid-configuration", "cleanup": "not-needed"}
    nonce = (nonce_factory or (lambda: secrets.token_hex(16)))()
    if not isinstance(nonce, str) or not _NONCE.fullmatch(nonce):
        return {"status": "invalid-pilot-id", "cleanup": "not-needed"}
    index = "bob-synthetic-pilot-" + nonce
    host, port, auth = cfg
    created = False
    cleanup = "not-needed"
    status = "create-not-confirmed"

    def request(method, path, body=None):
        conn = connection_factory(host, port)
        try:
            headers = {"Authorization": auth, "Accept": "application/json",
                       "Accept-Encoding": "identity"}
            payload = None
            if body is not None:
                payload = json.dumps(body, separators=(",", ":")).encode()
                headers["Content-Type"] = "application/json"
            conn.request(method, path, body=payload, headers=headers)
            response = conn.getresponse()
            raw = response.read(_LIMIT + 1)
            if len(raw) > _LIMIT:
                return None, None
            return response.status, json.loads(raw)
        finally:
            try:
                conn.close()
            except Exception:
                pass

    try:
        # Ambiguous create is not authorization to delete a remote index.
        cleanup = "creation-uncertain"
        code, value = request("PUT", "/" + index, {
            "settings": {"number_of_shards": 1, "number_of_replicas": 0},
            "mappings": {"dynamic": "strict", "_meta": {"bob_synthetic_pilot": nonce}, "properties": {
                "kind": {"type": "keyword"}, "family": {"type": "keyword"},
                "count": {"type": "integer"}}},
        })
        if (code in (200, 201) and isinstance(value, dict)
                and value.get("acknowledged") is True
                and value.get("index") == index):
            created = True
            status = "write-not-confirmed"
            written = True
            for i, sample in enumerate(_SAMPLE):
                code, value = request("PUT", f"/{index}/_create/{i}?refresh=wait_for", sample)
                if (code != 201 or not isinstance(value, dict)
                        or value.get("_index") != index
                        or value.get("_id") != str(i)
                        or value.get("result") != "created"):
                    written = False
                    break
            if written:
                status = "search-not-confirmed"
                code, value = request("POST", "/" + index + "/_search", {
                    "size": 0, "track_total_hits": True,
                    "query": {"bool": {"filter": [
                        {"term": {"kind": "synthetic"}},
                        {"term": {"family": "alpha"}}]}},
                    "aggs": {"count_sum": {"sum": {"field": "count"}}},
                })
                if code == 200 and isinstance(value, dict):
                    total = value.get("hits", {}).get("total", {})
                    count = value.get("aggregations", {}).get("count_sum", {}).get("value")
                    if (value.get("timed_out") is False
                            and value.get("_shards", {}).get("failed") == 0
                            and total == {"value": 2, "relation": "eq"}
                            and type(count) in (int, float) and count == 5):
                        status = "synthetic-search-confirmed"
        elif code == 400 and isinstance(value, dict):
            # A name conflict never grants ownership.
            cleanup = "not-owned"
    except Exception:
        pass
    finally:
        if created and retain_index:
            # Retain the unique index until the startup flag is disabled. Its
            # create-only name is the durable admission gate across restarts.
            cleanup = "retained-for-controlled-cleanup"
        elif created:
            cleanup = "not-confirmed"
            try:
                code, value = request("DELETE", "/" + index)
                if code == 200 and isinstance(value, dict) and value.get("acknowledged") is True:
                    cleanup = "confirmed"
            except Exception:
                pass
    return {"status": status, "cleanup": cleanup}


def inspect_retained_index(env, connection_factory=_connection):
    """Read-only check of exactly one retained pilot index after disabling writes.

    This is not deletion authorization. No generic index search, wildcard,
    or production index access. Return fixed categories, never raw documents.
    """
    if (env.get("BOB_OPENSEARCH_SYNTHETIC_PILOT_ENABLED") != "0"
            or env.get("BOB_OPENSEARCH_PLAN_CONFIRMED") != "free"
            or env.get("RENDER") != "true"):
        return "disabled"
    nonce = env.get("BOB_OPENSEARCH_SYNTHETIC_PILOT_ID", "")
    if not isinstance(nonce, str) or not _NONCE.fullmatch(nonce):
        return "invalid-pilot-id"
    cfg = _config(env)
    if cfg is None:
        return "invalid-configuration"
    index = "bob-synthetic-pilot-" + nonce
    host, port, auth = cfg

    def get(path):
        conn = connection_factory(host, port)
        try:
            conn.request("GET", path, headers={"Authorization": auth,
                         "Accept": "application/json", "Accept-Encoding": "identity"})
            response = conn.getresponse()
            raw = response.read(_LIMIT + 1)
            if len(raw) > _LIMIT:
                return None, None
            return response.status, json.loads(raw)
        finally:
            try:
                conn.close()
            except Exception:
                pass

    try:
        code, value = get("/" + index + "/_mapping")
        if code == 404:
            return "not-found"
        if code != 200 or not isinstance(value, dict) or set(value) != {index}:
            return "ownership-not-confirmed"
        mapping = value[index].get("mappings", {})
        if (mapping.get("_meta") != {"bob_synthetic_pilot": nonce}
                or mapping.get("dynamic") != "strict"
                or mapping.get("properties") != {
                    "kind": {"type": "keyword"}, "family": {"type": "keyword"},
                    "count": {"type": "integer"}}):
            return "ownership-not-confirmed"
        code, value = get("/" + index + "/_search?size=4&track_total_hits=true")
        if code != 200 or not isinstance(value, dict):
            return "contents-not-confirmed"
        hits = value.get("hits", {})
        if (value.get("timed_out") is not False
                or value.get("_shards", {}).get("failed") != 0
                or hits.get("total") != {"value": 3, "relation": "eq"}):
            return "contents-not-confirmed"
        docs = hits.get("hits")
        if not isinstance(docs, list) or len(docs) != 3:
            return "contents-not-confirmed"
        expected = {str(i): sample for i, sample in enumerate(_SAMPLE)}
        for doc in docs:
            if not isinstance(doc, dict) or doc.get("_index") != index:
                return "contents-not-confirmed"
            identity = doc.get("_id")
            if not isinstance(identity, str) or identity not in expected:
                return "contents-not-confirmed"
            source = doc.get("_source")
            if (not isinstance(source, dict) or type(source.get("count")) is not int
                    or source != expected.pop(identity)):
                return "contents-not-confirmed"
        return "synthetic-contents-confirmed" if not expected else "contents-not-confirmed"
    except Exception:
        return "inspection-not-confirmed"
