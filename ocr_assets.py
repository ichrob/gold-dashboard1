"""Serve fixed, integrity-checked OCR dependencies from Bob's own origin.

Only the bundled manifest is accepted; this is not a user-controlled proxy.
No browser headers, credentials or screenshots are forwarded to the CDN.
"""
import hashlib
import json
import shutil
import tempfile
from contextlib import contextmanager
from pathlib import Path
from urllib.request import HTTPRedirectHandler, Request, build_opener

PREFIX = "/ocr-assets/v5/"
ASSETS = json.loads(Path(__file__).with_name("ocr_assets.json").read_text())
MAX_BYTES = 8 * 1024 * 1024
EDGE = "https://bob-ocr-assets.robsimon.workers.dev/v1"
CHUNK = 64 * 1024


# Build complete outbound destinations exclusively from the bundled manifest.
# The incoming route may select an entry, but never contributes URL text.
def _fixed_targets(assets):
    return {name: (source, expected, f"{EDGE}/{expected}/{name}")
            for name, (source, expected) in assets.items()}


TARGETS = _fixed_targets(ASSETS)


class _NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


# Redirects are not part of the pinned manifest; treat them as fetch failures.
urlopen = build_opener(_NoRedirect()).open


@contextmanager
def verified_file(name):
    source, expected, edge_url = TARGETS[name]
    # Stage before serving so the browser can never execute a partial or
    # unverified engine. TemporaryFile stores bytes outside the Python heap.
    with tempfile.TemporaryFile() as file:
        for url in (edge_url, source):
            digest = hashlib.sha256()
            size = 0
            try:
                with urlopen(Request(url, headers={"User-Agent": "Bob-OCR-Assets/1.0"}), timeout=20) as response:
                    while block := response.read(CHUNK):
                        size += len(block)
                        if size > MAX_BYTES:
                            raise ValueError("Oversize OCR dependency")
                        digest.update(block)
                        file.write(block)
                if digest.hexdigest() != expected:
                    raise ValueError("Invalid OCR dependency")
                break
            except (OSError, ValueError):
                if url == source:
                    raise
                file.seek(0)
                file.truncate()
        file.seek(0)
        yield file, size


def serve(handler, path):
    name = path[len(PREFIX):]
    if name not in TARGETS:
        handler.send_error(404)
        return
    try:
        with verified_file(name) as (file, size):
            handler.send_response(200)
            handler.send_header("Content-Type", "application/javascript" if name.endswith(".js") else "application/octet-stream")
            handler.send_header("Content-Length", str(size))
            handler.send_header("Cache-Control", "public, max-age=31536000, immutable")
            handler.send_header("X-Content-Type-Options", "nosniff")
            handler.send_header("Cross-Origin-Resource-Policy", "same-origin")
            if name == "worker.min.js":
                # A normal same-origin worker has its own policy. Only its WASM engine
                # needs compile permission; no JavaScript eval or external connections.
                handler.send_header("Content-Security-Policy", "default-src 'none'; script-src 'self' 'wasm-unsafe-eval'; connect-src 'self'; object-src 'none'")
            handler.end_headers()
            if handler.command != "HEAD":
                shutil.copyfileobj(file, handler.wfile, CHUNK)
    except (BrokenPipeError, ConnectionResetError):
        return
    except Exception as error:
        print(f"BOB_OCR_ASSET name={name} error={type(error).__name__}", flush=True)
        handler.send_response(503)
        handler.send_header("Retry-After", "5")
        handler.send_header("Cache-Control", "no-store")
        handler.send_header("Content-Length", "0")
        handler.end_headers()
        return
