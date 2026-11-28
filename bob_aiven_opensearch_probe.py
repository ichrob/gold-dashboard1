"""Opt-in read-only Aiven OpenSearch connectivity pilot.

No index mutation, scheduler, automatic activation or production call site.
Only status categories are returned. Do not log exception details or URI.
"""
import base64
import http.client
import json
import re
import ssl
from urllib.parse import urlsplit, unquote

_HOST = re.compile(r"(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+aivencloud\.com\Z")
_MAX_BYTES = 16384


def _connection(host, port):
    return http.client.HTTPSConnection(host, port, timeout=3,
                                      context=ssl.create_default_context())


def probe(env, connection_factory=_connection):
    if (env.get("BOB_OPENSEARCH_PILOT_ENABLED") != "1"
            or env.get("BOB_OPENSEARCH_PLAN_CONFIRMED") != "free"
            or env.get("RENDER") != "true"):
        return "disabled"
    host = env.get("BOB_OPENSEARCH_HOST")
    uri = env.get("BOB_OPENSEARCH_URI")
    if not isinstance(host, str) or not _HOST.fullmatch(host):
        return "invalid-configuration"
    if (not isinstance(uri, str) or len(uri) > 2048
            or any(ord(c) < 33 or ord(c) == 127 for c in uri)):
        return "invalid-configuration"
    conn = None
    try:
        p = urlsplit(uri)
        if (p.scheme != "https" or p.hostname != host
                or p.port is None or not 1 <= p.port <= 65535
                or p.path not in {"", "/"} or p.query or p.fragment
                or not p.username or not p.password):
            return "invalid-configuration"
        user = unquote(p.username, errors="strict")
        password = unquote(p.password, errors="strict")
        if (not user or not password or ":" in user
                or any(ord(c) < 32 or ord(c) == 127 for c in user + password)):
            return "invalid-configuration"
        auth = base64.b64encode((user + ":" + password).encode()).decode("ascii")
        conn = connection_factory(host, p.port)
        conn.request("GET", "/_cluster/health?timeout=1s&filter_path=status,timed_out",
                     headers={"Authorization": "Basic " + auth,
                              "Accept": "application/json",
                              "Accept-Encoding": "identity"})
        response = conn.getresponse()
        if response.status in (401, 403):
            return "authentication-not-confirmed"
        if response.status != 200:
            return "http-not-confirmed"
        raw = response.read(_MAX_BYTES + 1)
        if len(raw) > _MAX_BYTES:
            return "response-not-confirmed"
        data = json.loads(raw)
        if (not isinstance(data, dict) or data.get("timed_out") is not False
                or data.get("status") not in ("green", "yellow", "red")):
            return "response-not-confirmed"
        return "cluster-" + data["status"]
    except ssl.SSLError:
        return "tls-not-confirmed"
    except Exception:
        return "connection-not-confirmed"
    finally:
        if conn is not None:
            try:
                conn.close()
            except Exception:
                pass
