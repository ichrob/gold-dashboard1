"""Private Cloudflare Python Worker for the isolated classic paper planner."""
import base64
import hashlib
import json
import tempfile
import zlib
from pathlib import Path
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError, reset_tzpath

from workers import DurableObject, Response, WorkerEntrypoint

def _prepare_model_runtime():
    """Initialize Zurich on the live DO filesystem, not the deploy snapshot."""
    # Actual provider snapshots may not preserve temporary files written while
    # the entry module is imported. Re-check and initialize before every model
    # import, with the same SHA-pinned IANA data as the original.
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
    # Validate the newly materialized zone in this runtime, not just the bytes.
    ZoneInfo("Europe/Zurich")

MAX_REQUEST = 1024 * 1024
MAX_RESPONSE = 2 * 1024 * 1024


ROUTES = ("https://model.internal/classic-plan", "https://model.internal/classic-select-inputs", "https://model.internal/model-price-plan")


def version_guard(request, env):
    if request.method != "POST" or str(request.url) not in ROUTES:
        return None, Response("Not found", status=404)
    expected = request.headers.get("X-Bob-Classic-Model-Version")
    try:
        actual = str(env.CF_VERSION_METADATA.id)
    except (AttributeError, TypeError):
        return None, Response("version-metadata-unavailable", status=409)
    if not expected or actual != expected:
        return None, Response("model-version-mismatch", status=409)
    return actual, None


class ClassicModel(DurableObject):
    """Stateless computation; the only authoritative ledger is ClassicLedger."""
    async def fetch(self, request):
        actual, rejected = version_guard(request, self.env)
        if rejected is not None:
            return rejected
        try:
            raw = await request.text()
            if len(raw.encode("utf-8")) > MAX_REQUEST:
                return Response("request-size", status=413)
            packet = json.loads(raw)
            if not isinstance(packet, dict):
                return Response("envelope", status=400)
            # Initialize the pinned timezone in this live DO before the first
            # model import. No temporary file from a deploy-time snapshot is
            # trusted, and no source or network fallback is used.
            _prepare_model_runtime()
            from classic_private_plan import plan, selection_inputs
            if str(request.url) == ROUTES[0]:
                if set(packet) != {"snapshot", "observationJson"}:
                    return Response("envelope", status=400)
                result = plan(packet["snapshot"], packet["observationJson"])
            elif str(request.url) == ROUTES[2]:
                from model_price_plan import plan_model
                result = plan_model(packet)
            else:
                if set(packet) != {"now", "classicMarket", "monitoring", "quotes", "issuerFx"}:
                    return Response("envelope", status=400)
                result = selection_inputs(packet)
            result = json.dumps(result, allow_nan=False, separators=(",", ":"))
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


class Default(WorkerEntrypoint):
    async def fetch(self, request):
        # The ledger calls the named private DO directly, never the ordinary
        # Python HTTP isolate (actual cold CPU exceeded the Free budget).
        return Response("Not found", status=404)
