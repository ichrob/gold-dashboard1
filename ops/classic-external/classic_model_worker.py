"""Private Cloudflare Python Worker for the isolated classic paper planner."""
import base64
import hashlib
import json
import tempfile
import zlib
from pathlib import Path
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError, reset_tzpath

from workers import Response, WorkerEntrypoint

# Pyodide may omit IANA data. Install the same pinned Zurich TZif used by the
# older paper Worker before importing original modules that resolve it.
try:
    ZoneInfo("Europe/Zurich")
except ZoneInfoNotFoundError:
    raw = zlib.decompress(base64.b64decode("eNoLicpMM2IgCBihGARCCGtRBWIWIBb8DwQqH141gOjCK2xtIPqUeBYDmH5UCKZPf/cB02cOBYM1iyq/ngCixYTvgGlx5rMQ+vM+MC3xeD2Ylry8AExLHZ4IpqX37BUA0TJr1oFp2TnzwbRczwQwLV/TCKYVcorAtGJMMphW8gkB08o2rmBaRccMTKvKqINpNR4JMK3O6gy2R/2rCZjWeKoKpjWvioFpraPsYFp7yw8wrbPkJZjWnXILTOu1nAbT+iV7wLRBylowbRh7U4CRmYkwZGDgAAcQ2y9Q4MooMAK5fAIMvD6+IQxOQOzsGgwiQhi4gISuIYir42usZ6pnoONraACi9Y25AJQrYgs="))
    if hashlib.sha256(raw).hexdigest() != "199062b1c30cfeb2375ec84c56df52be51891986a6293b7a124d3a62509f45e9":
        raise RuntimeError("invalid Zurich timezone")
    tz_root = Path(tempfile.mkdtemp())
    (tz_root / "Europe").mkdir()
    (tz_root / "Europe" / "Zurich").write_bytes(raw)
    reset_tzpath([str(tz_root)])

from classic_private_plan import plan

MAX_REQUEST = 1024 * 1024
MAX_RESPONSE = 2 * 1024 * 1024


class Default(WorkerEntrypoint):
    async def fetch(self, request):
        if request.method != "POST" or str(request.url) != "https://model.internal/classic-plan":
            return Response("Not found", status=404)
        expected = request.headers.get("X-Bob-Classic-Model-Version")
        try:
            actual = str(self.env.CF_VERSION_METADATA.id)
        except (AttributeError, TypeError):
            return Response("version-metadata-unavailable", status=409)
        if not expected or actual != expected:
            return Response("model-version-mismatch", status=409)
        try:
            raw = await request.text()
            if len(raw.encode("utf-8")) > MAX_REQUEST:
                return Response("request-size", status=413)
            packet = json.loads(raw)
            if not isinstance(packet, dict) or set(packet) != {"snapshot", "observationJson"}:
                return Response("envelope", status=400)
            result = json.dumps(plan(packet["snapshot"], packet["observationJson"]),
                                allow_nan=False, separators=(",", ":"))
            if len(result.encode("utf-8")) > MAX_RESPONSE:
                return Response("response-size", status=500)
            return Response(result, headers={"Content-Type": "application/json",
                                             "X-Bob-Classic-Model-Version": actual})
        except (ValueError, TypeError, KeyError, OverflowError, RecursionError):
            return Response("model-input", status=422)
        except Exception as exc:
            code = {"ModuleNotFoundError": "module", "ImportError": "module",
                    "AttributeError": "attribute", "RuntimeError": "runtime"}.get(type(exc).__name__, "model")
            return Response(code, status=500)
