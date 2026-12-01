"""Offline report-content deduplication; no database, network or deletion access.

Only explicit, reviewed envelopes are accepted. Context is retained verbatim as
structured JSON, including every occurrence; never infer that a field is disposable.
This pilot measures canonical JSON/gzip bytes, not provider quota.
"""
import argparse
import gzip
import hashlib
import json
import io
from decimal import Decimal
from pathlib import Path

MAX_INPUT = 32 * 1024**2
MAX_RECORDS = 20000
MAX_RECORD = 1024**2
MAX_PACKED = 64 * 1024**2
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


def parse_json(raw):
    def checked_float(token):
        value = float(token)
        if not Decimal(token).is_finite() or Decimal(token) != Decimal(repr(value)):
            raise ValueError("Decimal precision would be lost")
        return value
    def reject_constant(token):
        raise ValueError("Nonfinite JSON number")
    return json.loads(raw, object_pairs_hook=strict_pairs,
                      parse_float=checked_float, parse_constant=reject_constant)


def restore_storage(blob, expected_sha):
    """Restore only when the independent canonical source digest agrees."""
    if not isinstance(blob, bytes) or not 0 < len(blob) <= MAX_PACKED:
        raise ValueError("Invalid compressed size")
    if (not isinstance(expected_sha, str) or len(expected_sha) != 64
            or any(c not in "0123456789abcdef" for c in expected_sha)):
        raise ValueError("Independent source digest required")
    with gzip.GzipFile(fileobj=io.BytesIO(blob), mode="rb") as stream:
        raw = stream.read(MAX_PACKED + 1)
    if len(raw) > MAX_PACKED:
        raise ValueError("Compressed expansion budget exceeded")
    value = parse_json(raw)
    if isinstance(value, list):
        # Apply the same record/context/budget rules to the direct form.
        pack(value)
        records = value
    elif isinstance(value, dict):
        records = list(unpack(value))
    else:
        raise ValueError("Unknown report storage format")
    if canonical(value) != raw:
        raise ValueError("Noncanonical stored JSON")
    if hashlib.sha256(canonical(records)).hexdigest() != expected_sha:
        raise ValueError("Independent report digest mismatch")
    return records


def select_storage(records):
    """Choose the smallest verified gzip representation; direct wins ties.

    Returns a LOCAL compressed blob and measurements only. This does not
    authenticate the source, upload, authorize deletion or change a reader.
    """
    if not isinstance(records, list):
        raise ValueError("Expected list of reviewed envelopes")
    bundle = pack(records)
    original = canonical(records)
    reconstructed = canonical(list(unpack(bundle)))
    if original != reconstructed:
        raise ValueError("Canonical reconstruction mismatch")
    packed = canonical(bundle)
    if max(len(original), len(packed)) > MAX_PACKED:
        raise ValueError("Representation byte budget exceeded")
    direct = gzip.compress(original, mtime=0)
    delta = gzip.compress(packed, mtime=0)
    method, blob = ("delta-gzip", delta) if len(delta) < len(direct) else ("direct-gzip", direct)
    expected_sha = hashlib.sha256(original).hexdigest()
    if canonical(restore_storage(blob, expected_sha)) != original:
        raise ValueError("Selected storage roundtrip mismatch")
    return blob, dict(records=len(records), uniqueContents=len(bundle["contents"]),
                repeatedContents=len(records)-len(bundle["contents"]),
                canonicalBytesBefore=len(original), canonicalBytesAfter=len(packed),
                gzipBytesBefore=len(direct), gzipBytesAfter=len(delta),
                estimatedGzipNetBytes=len(direct)-len(delta),
                selectedMethod=method, selectedGzipBytes=len(blob),
                selectedGzipNetBytes=len(direct)-len(blob),
                canonicalSourceSha256=expected_sha,
                canonicalReconstructionVerified=True, physicalBytesFreed=0,
                remoteRestoreVerified=False, deletionPermitted=False)


def preview(records):
    _, report = select_storage(records)
    return report


def read_records(path):
    with Path(path).open("rb") as source:
        raw = source.read(MAX_INPUT+1)
    if len(raw) > MAX_INPUT:
        raise ValueError("Input file too large")
    records = parse_json(raw)
    if not isinstance(records, list):
        raise ValueError("Expected JSON array of reviewed envelopes")
    return records


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("input", help="Local reviewed report envelopes, JSON array")
    args = parser.parse_args()
    print(json.dumps(preview(read_records(args.input)), sort_keys=True))
