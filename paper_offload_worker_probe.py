"""Isolated, synthetic-only Python Worker capability probe for #2310.

No deployment configuration, public data input, credentials, database, network
calls, scheduled entrypoint or production wiring. Only fixed synthetic fixtures.
Cloudflare's actual CPU metric must be read separately, never inferred from wall time.
"""
from datetime import datetime, timezone
import base64
import hashlib
import io
import zlib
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
ZURICH_TZIF_ZLIB_B64 = "eNoLicpMM2IgCBihGARCCGtRBWIWIBb8DwQqH141gOjCK2xtIPqUeBYDmH5UCKZPf/cB02cOBYM1iyq/ngCixYTvgGlx5rMQ+vM+MC3xeD2Ylry8AExLHZ4IpqX37BUA0TJr1oFp2TnzwbRczwQwLV/TCKYVcorAtGJMMphW8gkB08o2rmBaRccMTKvKqINpNR4JMK3O6gy2R/2rCZjWeKoKpjWvioFpraPsYFp7yw8wrbPkJZjWnXILTOu1nAbT+iV7wLRBylowbRh7U4CRmYkwZGDgAAcQ2y9Q4MooMAK5fAIMvD6+IQxOQOzsGgwiQhi4gISuIYir42usZ6pnoONraACi9Y25AJQrYgs="
ZURICH_TZIF_SHA256 = "199062b1c30cfeb2375ec84c56df52be51891986a6293b7a124d3a62509f45e9"


def embedded_zurich():
    data = zlib.decompress(base64.b64decode(ZURICH_TZIF_ZLIB_B64, validate=True))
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


# Frozen reference digests independently logged by native CPython CI
# 46386888827 (09:04:53 UTC). A provider version upload executes this module
# at startup: mismatch must reject the version before any network deployment.
STARTUP_REFERENCE = {
    "/probe/winter": (
        "2c89daeaa5d8310df5096e5e6bc690d9f2c1f8f9c7bd4fe9b7b00bb0b30d2550",
        "4176008642e7bac94fef1ff918f676aa66572a39b6c491b2f0a73f4a5184c010",
        "aefa5eae7dc90d048ea3180ddd609963d8ec55307a8b22ecb5279be484c0bfe6",
        "4e994300a27fe3fd0724fd2606157b0c6e593c69ad60c723495d0413e793f813"),
    "/probe/summer": (
        "34a31951ee6b835682ed0a591cbcd9b7bd95d99810529383cd1b15e21cf47834",
        "a9dc0585c4acd8d773de8d3b75f6d152abe6eb5499bc572126780a50962a7cf0",
        "50f8c745ffc83a70a5b125e5ac44ddb4be6c2a27981c39c740861f4053c473a5",
        "f9ef14231450fc47468bc22eb781506c32aa3d5d65ec9456248bec82e9c41a8b"),
}


def validate_startup(reference=STARTUP_REFERENCE):
    if set(reference) != set(FIXTURES):
        raise ValueError("startup-reference-scope")
    for path, expected in reference.items():
        proof = run_probe(path)
        found = tuple(proof[k] for k in ("inputDigest", "previousStateDigest",
                      "nextStateDigest", "reportDigest"))
        if (found != expected or proof["history"] != 20 or proof["arms"] != 6
                or not proof["active"] or not proof["syntheticOnly"]
                or proof["persisted"] or proof["realOrders"]):
            raise ValueError("startup-parity-mismatch:" + path)
    return True


# This is deliberately not an HTTP call or CPU measurement. The upload must
# fail if the real provider startup cannot reproduce both fixed transitions.
STARTUP_PARITY = validate_startup()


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
