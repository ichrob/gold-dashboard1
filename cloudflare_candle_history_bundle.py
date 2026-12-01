"""Offline, content-addressed historical candle pages for private R2.

No network calls, credentials, DDL, or production migration. A caller must
verify the full source snapshot, budget, and immutable object publication
before treating these individually verified pages as an archive.
"""
import gzip
import hashlib
import io
import json

from cloudflare_candle_delta import canonical
from cloudflare_candle_history_receipt import normalized_page, receipt, verify_page

MAX_PAGE_BYTES = 1_500_000

def _sha(raw):
    return hashlib.sha256(raw).hexdigest()

def pack(rows, *, now, after=None):
    clean = normalized_page(rows, now=now, after=after)
    if not clean:
        raise ValueError("empty archive page")
    raw = canonical(clean).encode("ascii")
    if len(raw) > MAX_PAGE_BYTES:
        raise ValueError("archive page too large")
    # GzipFile avoids platform-dependent OS header in gzip.compress(mtime=0).
    out = io.BytesIO()
    with gzip.GzipFile(fileobj=out, mode="wb", mtime=0, filename="") as stream:
        stream.write(raw)
    compressed = out.getvalue()
    checksum = _sha(compressed)
    return {
        "key": "gold-candle-history/v1/" + checksum + ".json.gz",
        "codec": "gzip-json-v1",
        "compressedBytes": len(compressed),
        "uncompressedBytes": len(raw),
        "compressedSha256": checksum,
        "sourceReceipt": receipt(clean, now=now, after=after),
    }, compressed

def restore(manifest, compressed, *, now, after=None):
    if not isinstance(compressed, bytes) or not 0 < len(compressed) <= MAX_PAGE_BYTES:
        raise ValueError("invalid compressed page")
    checksum = _sha(compressed)
    if (manifest.get("codec") != "gzip-json-v1"
            or manifest.get("key") != "gold-candle-history/v1/" + checksum + ".json.gz"
            or manifest.get("compressedSha256") != checksum
            or manifest.get("compressedBytes") != len(compressed)):
        raise ValueError("compressed object mismatch")
    expected_size = manifest.get("uncompressedBytes")
    if type(expected_size) is not int or not 0 < expected_size <= MAX_PAGE_BYTES:
        raise ValueError("invalid declared archive size")
    with gzip.GzipFile(fileobj=io.BytesIO(compressed), mode="rb") as stream:
        raw = stream.read(expected_size + 1)
    if len(raw) != expected_size:
        raise ValueError("decompressed size mismatch")
    rows = json.loads(raw)
    if not rows or canonical(rows).encode("ascii") != raw:
        raise ValueError("noncanonical or empty archive page")
    verify_page(manifest["sourceReceipt"], rows, now=now, after=after)
    return rows
