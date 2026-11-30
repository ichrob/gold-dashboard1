"""Offline historical candle migration receipts; never connects to production.

Preserve the original PostgreSQL evidence identity and recorded_at independently
of the D1 current-window digest. Pages are bounded, keyset ordered, and verified
against an independently supplied source receipt. A page receipt is NOT a
complete migration receipt; source snapshot consistency and complete coverage
must be established separately before cutover.
"""
import hashlib
import json
import re
from datetime import datetime

from cloudflare_candle_delta import canonical
from candle_reliability import validated

PAGE_LIMIT = 500
HEX64 = re.compile(r"[0-9a-f]{64}")
CLOCK = re.compile(r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}\.\d{6}Z")

def normalized_page(rows, *, now, after=None):
    """Validate detached archive rows without rewriting source metadata."""
    if not isinstance(rows, list) or len(rows) > PAGE_LIMIT:
        raise ValueError("invalid page size")
    out = []
    previous = after
    for row in rows:
        if not isinstance(row, dict) or set(row) != {
            "source_key", "open_time", "fingerprint", "payload", "recorded_at"
        }:
            raise ValueError("invalid archive row")
        key, clock, fingerprint = (row["source_key"], row["open_time"], row["fingerprint"])
        if type(clock) is not int or not isinstance(fingerprint, str) or not HEX64.fullmatch(fingerprint):
            raise ValueError("invalid original identity")
        timestamp = row["recorded_at"]
        if not isinstance(timestamp, str) or not CLOCK.fullmatch(timestamp):
            raise ValueError("original UTC timestamp with microseconds required")
        datetime.strptime(timestamp, "%Y-%m-%dT%H:%M:%S.%fZ")
        payload = row["payload"]
        cleaned = validated(key, [payload], now)
        if cleaned[0] != payload or payload["openTime"] != clock:
            raise ValueError("original payload mismatch")
        identity = (key, clock, fingerprint)
        if previous is not None and identity <= previous:
            raise ValueError("page out of order or duplicate identity")
        previous = identity
        # Do not recompute PostgreSQL's JSONB fingerprint from Python JSON.
        # The source fingerprint is retained as source evidence, not claimed
        # to be the same as D1's canonical payload hash.
        out.append(json.loads(canonical(row)))
    return out

def receipt(rows, *, now, after=None):
    records = normalized_page(rows, now=now, after=after)
    def identity(r):
        return (r["source_key"], r["open_time"], r["fingerprint"])
    return {
        "count": len(records),
        "first": identity(records[0]) if records else None,
        "last": identity(records[-1]) if records else None,
        "sha256": hashlib.sha256(canonical(records).encode()).hexdigest(),
    }

def verify_page(source_receipt, destination_rows, *, now, after=None):
    """Do not acknowledge missing rows, changed metadata or reordered evidence."""
    actual = receipt(destination_rows, now=now, after=after)
    # JSON manifest storage turns identity tuples into arrays. Compare their
    # canonical JSON representation and return the verified cursor as a tuple.
    if canonical(actual) != canonical(source_receipt):
        raise ValueError("archive page verification failed")
    return actual["last"]
