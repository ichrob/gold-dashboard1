"""Private Cloudflare service-binding adapter for Bob's two paper simulations."""
import base64
import hashlib
import tempfile
import zlib
from pathlib import Path
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError, reset_tzpath

from workers import Response, WorkerEntrypoint

# Pyodide may omit IANA data. Install the same verified TZif as the host probe
# before importing models that resolve Europe/Zurich at module startup.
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

from paper_offload_entry_pilot import MAX_BYTES, canonical, decode
from paper_offload_simulation_tick import evaluate


class Default(WorkerEntrypoint):
    async def fetch(self, request):
        return Response("Not found", status=404)

    def transition(self, snapshot, saved=None):
        if not isinstance(snapshot, str) or len(snapshot) > MAX_BYTES:
            raise ValueError("invalid snapshot")
        request = decode(snapshot.encode("utf-8"))
        if saved is not None:
            if not isinstance(saved, str):
                raise ValueError("invalid checkpoint")
            request["state"] = decode(saved.encode("utf-8"))
        result = evaluate(request)
        result["stateJson"] = canonical(result.pop("state")).decode("utf-8")
        return canonical(result).decode("utf-8")
