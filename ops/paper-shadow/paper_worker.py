"""Private Cloudflare DO adapter for Bob's two original paper research simulations."""
from workers import DurableObject, Response, WorkerEntrypoint


def _prepare_model_runtime():
    import base64
    import hashlib
    import tempfile
    import zlib
    from pathlib import Path
    from zoneinfo import ZoneInfo, ZoneInfoNotFoundError, reset_tzpath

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

def _guard(request, env):
    if request.method != "POST" or str(request.url) != "https://model.internal/transition":
        return None, Response("Not found", status=404)
    # Preserve the existing optional version guard for legacy diagnostic
    # consumers. No request body is read in the HTTP router.
    expected_version = request.headers.get("X-Bob-Model-Version")
    if expected_version is None:
        return None, None
    try:
        actual_version = str(env.CF_VERSION_METADATA.id)
    except (AttributeError, TypeError):
        return None, Response("version-metadata-unavailable", status=409)
    if actual_version != expected_version:
        return None, Response("model-version-mismatch", status=409)
    return actual_version, None


class ShadowModelCompute(DurableObject):
    """Stateless computation, not an account ledger or a checkpoint writer."""

    async def fetch(self, request):
        actual_version, rejected = _guard(request, self.env)
        if rejected is not None:
            return rejected
        try:
            # Only the long-CPU compute object initializes the original pure
            # model and its verified timezone, never the HTTP router.
            _prepare_model_runtime()
            import json
            from paper_offload_entry_pilot import MAX_BYTES
            raw = await request.text()
            if len(raw) > 6 * MAX_BYTES:
                return Response("envelope", status=413)
            packet = json.loads(raw)
            if not isinstance(packet, dict) or not {"snapshot"} <= packet.keys() <= {"snapshot", "saved"}:
                return Response("envelope", status=400)
            result = self.transition(packet["snapshot"], packet.get("saved"))
            headers = {"Content-Type": "application/json",
                       "X-Bob-Shadow-Compute": "sqlite-do-v1"}
            if actual_version is not None:
                headers["X-Bob-Model-Version"] = actual_version
            return Response(result, headers=headers)
        except (ValueError, TypeError, KeyError, OverflowError, RecursionError) as exc:
            known = {"checkpoint digest mismatch": "predecessor-digest",
                     "simulation did not accept observation": "clock",
                     "payload-too-large": "size", "request-too-large": "size"}
            return Response(known.get(str(exc), "model-input"), status=422)
        except Exception as exc:
            code = {"ModuleNotFoundError": "module", "ImportError": "module",
                    "AttributeError": "attribute", "RuntimeError": "runtime"}.get(type(exc).__name__, "model")
            return Response(code, status=500)

    def transition(self, snapshot, saved=None):
        import hashlib
        from paper_offload_entry_pilot import MAX_BYTES, canonical, decode
        from paper_offload_simulation_tick import advance_checked
        if not isinstance(snapshot, str) or len(snapshot) > MAX_BYTES:
            raise ValueError("invalid snapshot")
        request = decode(snapshot.encode("utf-8"))
        if saved is not None:
            if not isinstance(saved, str):
                raise ValueError("invalid checkpoint")
            request["state"] = decode(saved.encode("utf-8"))
        state_bytes = canonical(advance_checked(request, reuse_signal_context=True, owned_state=True))
        # The private checkpoint consumer only needs these three fields. Hash
        # the exact canonical bytes we are about to send, without re-encoding
        # the full model state or sorting and hashing the candle bundle again.
        result = dict(stateJson=state_bytes.decode("utf-8"),
                      nextStateDigest=hashlib.sha256(state_bytes).hexdigest(),
                      realOrders=False)
        return canonical(result).decode("utf-8")


class Default(WorkerEntrypoint):
    async def fetch(self, request):
        _, rejected = _guard(request, self.env)
        if rejected is not None:
            return rejected
        try:
            namespace = self.env.SHADOW_COMPUTE
            stub = namespace.get(namespace.idFromName("shadow-model-compute-v1"))
            return await stub.fetch(request)
        except Exception:
            # No direct Python fallback into the measured-over-budget path.
            return Response("compute-unavailable", status=503)
