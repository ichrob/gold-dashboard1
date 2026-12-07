"""Resolve legacy research hours from a pinned final PostgreSQL clock inventory."""
from datetime import datetime, timezone
from functools import lru_cache
import gzip
import io
import json

from cloudflare_candle_history_r2 import exchange
from cloudflare_candle_history_receipt import HEX64, receipt


@lru_cache(maxsize=2)
def _inventory(catalog_sha, key):
    if key not in ('biquote/1h', 'xaus/1h') or not HEX64.fullmatch(catalog_sha):
        raise ValueError('Invalid final hour inventory pin')
    catalog = json.loads(exchange('snapshots', catalog_sha))
    if (catalog.get('kind') != 'verified-postgresql-h1-revisions-and-clock-proof'
            or catalog.get('version') != 1):
        raise ValueError('Invalid final hour catalog')
    entries = {s['key']: s for s in catalog['series']}
    if len(catalog['series']) != 2 or set(entries) != {'biquote/1h', 'xaus/1h'}:
        raise ValueError('Incomplete final hour catalog')
    entry = entries[key]
    if not all(isinstance(entry.get(f), str) and HEX64.fullmatch(entry[f])
               for f in ('clockProof', 'manifest', 'sourceSha256')):
        raise ValueError('Invalid final hour receipt identity')
    page = exchange('pages', entry['clockProof'])
    with gzip.GzipFile(fileobj=io.BytesIO(page)) as stream:
        raw = stream.read(4_000_001)
    if len(raw) > 4_000_000:
        raise ValueError('Final hour inventory exceeds limit')
    proof = json.loads(raw)
    clocks = proof['allVisibleClocks']
    if (proof.get('version') != 1 or proof.get('key') != key or proof.get('cut') != catalog['cut']
            or proof.get('manifest') != entry['manifest'] or proof.get('sourceSha256') != entry['sourceSha256']
            or not isinstance(clocks, dict) or len(clocks) != entry['clocks']
            or any(not t.isascii() or not t.isdigit() or int(t) <= 0 or str(int(t)) != t
                   or int(t) % 3600000 or type(p.get('count')) is not int or p['count'] <= 0
                   for t, p in clocks.items())
            or sum(p['count'] for p in clocks.values()) != entry['count']):
        raise ValueError('Final hour inventory differs from source catalog')
    cut = datetime.fromisoformat(catalog['cut'].replace('Z', '+00:00'))
    if cut.tzinfo is None:
        raise ValueError('Final hour snapshot needs an absolute cutoff')
    return cut.astimezone(timezone.utc), entry, clocks


def final_coverage(pin, key, clocks, drain, now_ms, manifest):
    # The configured drain is the actual confirmed legacy write boundary.
    # A source snapshot taken before it cannot prove an absent clock.
    cut, entry, inventory = _inventory(pin, key)
    epoch = datetime(1970, 1, 1, tzinfo=timezone.utc)
    delta = cut - epoch
    micros = (delta.days * 86400 + delta.seconds) * 1_000_000 + delta.microseconds
    if (type(drain) is not int or not 0 < drain * 1000 <= micros <= now_ms * 1000
            or manifest != entry['manifest'] or any(clock >= drain for clock in clocks)):
        raise ValueError('Final source snapshot does not cover the verified drain')
    # The reader accepts milliseconds. Round up to include a last sub-ms
    # original. Its exact per-clock count and hash are verified independently.
    cutoff_ms = (micros + 999) // 1000
    empty = receipt([], now=cut.timestamp())
    selected = {str(clock): inventory.get(str(clock), empty) for clock in clocks}
    return dict(version='original-hour-coverage-v1', sourceKey=key, manifest=manifest,
                sourceReceiptSha256=entry['sourceSha256'], deltas=[], asOfMs=cutoff_ms, clocks=selected)
