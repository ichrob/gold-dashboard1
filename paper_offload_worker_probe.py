"""Isolated, synthetic-only Python Worker capability probe for #2310.

No deployment configuration, public data input, credentials, database, network
calls, scheduled entrypoint or production wiring. Only fixed synthetic fixtures.
Cloudflare's actual CPU metric must be read separately, never inferred from wall time.
"""
from datetime import datetime, timezone
import base64
import hashlib
import io
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError
from urllib.parse import urlsplit

import entry_opportunity_study as study
import paper_offload_entry_pilot as pilot

PROBE_VERSION = "bob-paper-worker-synthetic-v1"

# Exact IANA Europe/Zurich TZif from CPython's tzdata 2026.2 (IANA 2026b).
# The IANA compiled timezone data is public domain. No hand-written DST rule.
# https://pypi.org/project/tzdata/2026.2/ ; https://www.iana.org/time-zones
# Cloudflare validation 10021: Pyodide lacks the tzdata package. Use this
# pinned file only for the isolated probe when system zoneinfo is absent.
ZURICH_TZIF_B64 = "VFppZjIAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAQAAAAEAAAAAAAAAVFppZjIAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAlAAAABAAAABH/////JPDqgP////9x1AaG/////8oXagD/////yuJxAP/////L90wA/////8zCUwAAAAAAFSPrkAAAAAAWE9yQAAAAABcDzZAAAAAAF/O+kAAAAAAY46+QAAAAABnToJAAAAAAGsORkAAAAAAbvL0QAAAAABysrhAAAAAAHZyfEAAAAAAejJAQAAAAAB98gRAAAAAAIGxyEAAAAAAhXGMQAAAAACJMVBAAAAAAIzxFEAAAAAAkLDYQAAAAACUcJxAAAAAAJgwYEAAAAAAnBUOQAAAAACf1NJAAAAAAKOUlkAAAAAAp1RaQAAAAACrFB5AAAAAAK7T4kAAAAAAspOmQAAAAAC2U2pAAAAAALoTLkAAAAAAvdLyQAAAAADBkrZAAAAAAMV3ZEAEDAgMCAwIDAgMCAwIDAgMCAwIDAgMCAwIDAgMCAwIDAgMCAwIDAgMCAwIAAAgAAAAAAAb6AAQAABwgAQgAAA4QAA1MTVQAQk1UAENFU1QAQ0VUAApDRVQtMUNFU1QsTTMuNS4wLE0xMC41LjAvMwo="
ZURICH_TZIF_SHA256 = "199062b1c30cfeb2375ec84c56df52be51891986a6293b7a124d3a62509f45e9"


def embedded_zurich():
    data = base64.b64decode(ZURICH_TZIF_B64, validate=True)
    if hashlib.sha256(data).hexdigest() != ZURICH_TZIF_SHA256:
        raise ValueError("zurich-tzdata-digest")
    return ZoneInfo.from_file(io.BytesIO(data), key="Europe/Zurich")


def probe_zoneinfo(factory=ZoneInfo):
    try:
        factory("Europe/Zurich")
    except ZoneInfoNotFoundError:
        exact = embedded_zurich()
        def only_zurich(key):
            if key != "Europe/Zurich":
                raise ZoneInfoNotFoundError(key)
            return exact
        return only_zurich
    return factory


# This adapter is applied only in the isolated Worker module; the production
# study and its decision rules remain unmodified.
if study.ZoneInfo is ZoneInfo:
    study.ZoneInfo = probe_zoneinfo()




def inputs(now, price=2600, direction="LONG"):
    sign = 1 if direction == "LONG" else -1
    bundle = {"spots": {"xaus": price, "is_genuine_xauusd_spot": True,
                        "spot_price_as_of": datetime.fromtimestamp(
                            now / 1000, timezone.utc).isoformat()}}
    trial = dict(version=study.VERSION, comparisonOnly=True, status="observed",
                 direction=direction, checkedAt=now, sourceAt=now,
                 barAt=(now // 300000 - 1) * 300000,
                 arms={k: dict(allowed=k != "zones",
                               plan=dict(direction=direction, entry=price,
                                         stop=price-sign*2, target=price+sign*4))
                       for k in study.ARMS})
    market = dict(ready=True, priceFresh=True, session=dict(entryAllowed=True),
                  direction=direction, price=price, dataAt=now,
                  entryOpportunityStudy=trial)
    return bundle, market


def fixture(date, offset):
    now = int(datetime.fromisoformat(date + "T08:00:00" + offset).timestamp() * 1000)
    state = study.seed(now - 60000)
    b, m = inputs(now - 30000)
    state = study.advance(state, b, m, now - 30000)
    if state["inputStatus"] != "night-pause":
        raise ValueError("timezone-boundary")
    for i in range(21):
        at = now + i * 300000
        b, m = inputs(at)
        state = study.advance(state, b, m, at)
        b, m = inputs(at + 30000, 2604)
        state = study.advance(state, b, m, at + 30000)
    if len(state["recent"]) != 20 or state["completedPairs"] != 21:
        raise ValueError("synthetic-history")
    at = now + 21 * 300000
    b, m = inputs(at, direction="SHORT")
    return pilot.canonical(pilot.compact_request(state, b, m, at))


# Python Workers snapshot top-level initialization. No request-provided state.
# The platform must successfully import the real study, including ZoneInfo.
FIXTURES = {"/probe/winter": fixture("2026-11-30", "+01:00"),
            "/probe/summer": fixture("2026-06-08", "+02:00")}


def run_probe(path):
    raw = FIXTURES[path]
    result = pilot.evaluate(pilot.decode(raw))
    encoded = pilot.canonical(result)
    return dict(protocol=PROBE_VERSION, strategyVersion=study.VERSION,
                scenario=path, syntheticOnly=True, realOrders=False,
                persisted=False, inputDigest=result["inputDigest"],
                previousStateDigest=result["previousStateDigest"],
                nextStateDigest=result["nextStateDigest"],
                reportDigest=pilot.digest(result["report"]),
                requestBytes=len(raw), responseBytes=len(encoded),
                history=len(result["state"]["recent"]),
                arms=len(result["state"]["arms"]),
                active=result["report"]["active"],
                observationAt=result["observationAt"],
                providerCpuVerified=False)


def response_for(method, url):
    parsed = urlsplit(url)
    if method != "GET" or parsed.query or parsed.path not in FIXTURES:
        return 404, b'{"status":"not-found"}'
    return 200, pilot.canonical(run_probe(parsed.path))


# The actual Cloudflare interface is optional for ordinary CPython CI.
# Missing Workers module on the host is never treated as a provider proof.
try:
    from workers import Response, WorkerEntrypoint
except ModuleNotFoundError as exc:
    if exc.name != "workers":
        raise
else:
    class Default(WorkerEntrypoint):
        async def fetch(self, request):
            status, body = response_for(request.method, request.url)
            return Response(body.decode("ascii"), status=status, headers={
                "Content-Type": "application/json", "Cache-Control": "no-store"})
