"""Offline report-content deduplication; no database, network or deletion access.

Only explicit, reviewed envelopes are accepted. Context is retained verbatim as
structured JSON, including every occurrence; never infer that a field is disposable.
This pilot measures canonical JSON/gzip bytes, not provider quota.
"""
import argparse
import gzip
import hashlib
import json
from decimal import Decimal
from pathlib import Path

MAX_INPUT = 32 * 1024**2
MAX_RECORDS = 20000
MAX_RECORD = 1024**2
FORMAT = "bob-report-delta-preview-v1"
FIELDS = {"reportType", "schemaVersion", "context", "content"}


def canonical(value):
    return json.dumps(value, sort_keys=True, ensure_ascii=True, allow_nan=False,
                      separators=(",", ":")).encode("ascii")


def strict_pairs(pairs):
    obj = {}
    for key, value in pairs:
        if key in obj:
            raise ValueError("Duplicate JSON key")
        obj[key] = value
    return obj


def identity(record):
    if not isinstance(record, dict) or set(record) != FIELDS:
        raise ValueError("Explicit reviewed report envelope required")
    for name in ("reportType", "schemaVersion"):
        if not isinstance(record[name], str) or not record[name].strip():
            raise ValueError("Missing report identity")
    if not isinstance(record["context"], dict) or not record["context"]:
        raise ValueError("Occurrence context required")
    return {k: record[k] for k in ("reportType", "schemaVersion", "content")}


def pack(records):
    contents, occurrences = {}, []
    input_bytes = 0
    for record in records:
        if len(occurrences) >= MAX_RECORDS:
            raise ValueError("Record budget exceeded")
        original = canonical(record)
        input_bytes += len(original)
        if len(original) > MAX_RECORD or input_bytes > MAX_INPUT:
            raise ValueError("Input byte budget exceeded")
        value = identity(record)
        raw = canonical(value)
        key = hashlib.sha256(raw).hexdigest()
        if key in contents and canonical(contents[key]) != raw:
            raise ValueError("Hash collision")
        contents.setdefault(key, value)
        occurrences.append({"ref": key, "context": record["context"]})
    return {"format": FORMAT, "contents": contents, "occurrences": occurrences}


def unpack(bundle):
    if set(bundle) != {"format", "contents", "occurrences"} or bundle["format"] != FORMAT:
        raise ValueError("Invalid bundle")
    contents, occurrences = bundle["contents"], bundle["occurrences"]
    if len(occurrences) > MAX_RECORDS or len(contents) > len(occurrences):
        raise ValueError("Invalid bundle size")
    for key, value in contents.items():
        if set(value) != {"reportType", "schemaVersion", "content"} or \
                hashlib.sha256(canonical(value)).hexdigest() != key:
            raise ValueError("Content hash mismatch")
    used, size = set(), 0
    for item in occurrences:
        if set(item) != {"ref", "context"} or item["ref"] not in contents:
            raise ValueError("Invalid occurrence reference")
        used.add(item["ref"])
        record = dict(contents[item["ref"]], context=item["context"])
        identity(record)
        raw = canonical(record)
        size += len(raw)
        if len(raw) > MAX_RECORD or size > MAX_INPUT:
            raise ValueError("Restore budget exceeded")
        yield record
    if used != set(contents):
        raise ValueError("Unreferenced content")


def preview(records):
    original = canonical(records)
    bundle = pack(records)
    reconstructed = canonical(list(unpack(bundle)))
    if original != reconstructed:
        raise ValueError("Canonical reconstruction mismatch")
    packed = canonical(bundle)
    before = len(gzip.compress(original, mtime=0))
    after = len(gzip.compress(packed, mtime=0))
    return dict(records=len(records), uniqueContents=len(bundle["contents"]),
                repeatedContents=len(records)-len(bundle["contents"]),
                canonicalBytesBefore=len(original), canonicalBytesAfter=len(packed),
                gzipBytesBefore=before, gzipBytesAfter=after,
                estimatedGzipNetBytes=before-after,
                canonicalReconstructionVerified=True, physicalBytesFreed=0,
                deletionPermitted=False)


def read_records(path):
    with Path(path).open("rb") as source:
        raw = source.read(MAX_INPUT+1)
    if len(raw) > MAX_INPUT:
        raise ValueError("Input file too large")
    def checked_float(token):
        value = float(token)
        if not Decimal(token).is_finite() or Decimal(token) != Decimal(repr(value)):
            raise ValueError("Decimal precision would be lost")
        return value
    def reject_constant(token):
        raise ValueError("Nonfinite JSON number")
    records = json.loads(raw, object_pairs_hook=strict_pairs,
                         parse_float=checked_float, parse_constant=reject_constant)
    if not isinstance(records, list):
        raise ValueError("Expected JSON array of reviewed envelopes")
    return records


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("input", help="Local reviewed report envelopes, JSON array")
    args = parser.parse_args()
    print(json.dumps(preview(read_records(args.input)), sort_keys=True))
