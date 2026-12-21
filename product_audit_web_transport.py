"""Bounded, authenticated browser product-report transport.

The scanner shares only overlapping loads; it keeps no completed report cache.
The existing push report admission remains the sole database admission gate.
"""
import gzip
import json
import threading
from concurrent.futures import Future

MAX_FOLLOWERS = 6
# Bounded browser-only relay deadline. The push admission gate remains unchanged.
# Leave followers time for the same owner to finish serializing the report.
UPSTREAM_SECONDS = 26
WAIT_SECONDS = 30
MAX_BYTES = 2 * 1024 * 1024
_lock = threading.Lock()
_flight = None
_followers = 0


def _encode(report):
    # Complete strictly valid JSON before sending a 200 response. Compress once
    # for overlapping requests, rather than each WebView transferring 100+ kB.
    plain = json.dumps(report, ensure_ascii=False, separators=(',', ':'),
                       allow_nan=False).encode('utf-8')
    if len(plain) > MAX_BYTES:
        raise ValueError('product audit response too large')
    packed = gzip.compress(plain, compresslevel=1, mtime=0) if len(plain) >= 1024 else None
    if packed is not None and len(packed) >= len(plain):
        packed = None
    return plain, packed


def read(loader):
    global _flight, _followers
    with _lock:
        owner = _flight is None
        if owner:
            future = _flight = Future()
        else:
            if _followers >= MAX_FOLLOWERS:
                raise TimeoutError('product audit relay capacity')
            future = _flight
            _followers += 1
    if not owner:
        try:
            return future.result(timeout=WAIT_SECONDS)
        finally:
            with _lock:
                _followers -= 1
    try:
        wire = _encode(loader())
        future.set_result(wire)
        return wire
    except BaseException as exc:
        future.set_exception(exc)
        raise
    finally:
        with _lock:
            if _flight is future:
                _flight = None
