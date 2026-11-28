"""Lossless normalized adapter for the actual daily intraday research row.

Identical top-level JSON value chunks are shared across days; each dated
manifest retains all metadata and exact section references. No source mutation,
automatic import, or retention activation. Reject instead of truncating.
"""
import base64
import hashlib
import json
from datetime import date, datetime

import cumulative_report_store as store

MAX_REPORT = 65536
CHUNK_BYTES = 8192
MAX_FIELDS = 48
HEX = frozenset("0123456789abcdef")


def _json(value):
    return json.dumps(value, sort_keys=True, ensure_ascii=False,
                      allow_nan=False, separators=(",", ":")).encode("utf-8")


def _digest(entry):
    return next(iter(store._entries([entry])))


def _hex(value):
    return isinstance(value, str) and len(value) == 64 and set(value) <= HEX


def pack(row):
    """Input is the six-column source row, not a dashboard projection."""
    day, version, calculated_at, input_sha, status, report = row
    if (type(day) is not date or not isinstance(calculated_at, datetime)
            or calculated_at.utcoffset() is None or not _hex(input_sha)
            or not isinstance(version, str) or not 0 < len(version) <= 128
            or status not in ("descriptive_only", "insufficient_data")
            or not isinstance(report, dict) or not 0 < len(report) <= MAX_FIELDS
            or any(not isinstance(k, str) or not 0 < len(k) <= 128 for k in report)
            or report.get("version") != version or report.get("status") != status):
        raise ValueError("invalid research source row")
    raw = _json(report)
    if len(raw) > MAX_REPORT:
        raise ValueError("research report exceeds bound")
    entries = {}
    fields = {}
    for key, value in sorted(report.items()):
        data = _json(value)
        refs = []
        for start in range(0, len(data), CHUNK_BYTES):
            chunk = data[start:start+CHUNK_BYTES]
            chunk_sha = hashlib.sha256(chunk).hexdigest()
            entry = {"sourceId": "intraday-chunk-v1:" + chunk_sha,
                     "record": {"kind": "intraday-chunk-v1",
                                "data": base64.b64encode(chunk).decode("ascii")}}
            digest = _digest(entry)
            entries[digest] = entry
            refs.append(digest)
        fields[key] = refs
    record = {"kind": "intraday-manifest-v1", "day": day.isoformat(),
              "version": version, "calculatedAt": calculated_at.isoformat(),
              "inputSha": input_sha, "status": status,
              "reportSha": hashlib.sha256(raw).hexdigest(), "fields": fields}
    manifest = {"sourceId": "intraday-manifest-v1:" + hashlib.sha256(_json(record)).hexdigest(),
                "record": record}
    manifest_digest = _digest(manifest)
    entries[manifest_digest] = manifest
    # Enforce actual shared store budgets; an unusual oversized manifest or
    # batch is rejected with the original row untouched.
    store._entries(list(entries.values()))
    return manifest_digest, list(entries.values())


def unpack(manifest_digest, entries):
    if not _hex(manifest_digest):
        raise ValueError("invalid manifest digest")
    store._entries(entries)
    lookup = {_digest(e): e for e in entries}
    manifest = lookup.get(manifest_digest)
    if manifest is None:
        raise ValueError("missing manifest")
    m = manifest["record"]
    required = {"kind", "day", "version", "calculatedAt", "inputSha",
                "status", "reportSha", "fields"}
    if (set(m) != required or m["kind"] != "intraday-manifest-v1"
            or manifest["sourceId"] != "intraday-manifest-v1:" + hashlib.sha256(_json(m)).hexdigest()
            or not isinstance(m["fields"], dict) or not 0 < len(m["fields"]) <= MAX_FIELDS
            or not _hex(m["reportSha"])):
        raise ValueError("invalid manifest")
    report = {}
    used = {manifest_digest}
    total = 0
    for key, refs in m["fields"].items():
        if (not isinstance(key, str) or not 0 < len(key) <= 128
                or not isinstance(refs, list) or not 0 < len(refs) <= MAX_REPORT//CHUNK_BYTES+1):
            raise ValueError("invalid section")
        chunks = []
        for ref in refs:
            if not _hex(ref) or ref not in lookup:
                raise ValueError("missing report section")
            e = lookup[ref]
            c = e["record"]
            if set(c) != {"kind", "data"} or c["kind"] != "intraday-chunk-v1":
                raise ValueError("invalid section record")
            data = base64.b64decode(c["data"], validate=True)
            if (not 0 < len(data) <= CHUNK_BYTES
                    or e["sourceId"] != "intraday-chunk-v1:" + hashlib.sha256(data).hexdigest()):
                raise ValueError("invalid section content")
            total += len(data)
            if total > MAX_REPORT:
                raise ValueError("section budget exceeded")
            chunks.append(data)
            used.add(ref)
        raw = b"".join(chunks)
        value = json.loads(raw)
        if _json(value) != raw:
            raise ValueError("noncanonical section")
        report[key] = value
    if used != set(lookup) or hashlib.sha256(_json(report)).hexdigest() != m["reportSha"]:
        raise ValueError("report integrity mismatch")
    row = (date.fromisoformat(m["day"]), m["version"],
           datetime.fromisoformat(m["calculatedAt"]), m["inputSha"], m["status"], report)
    # Revalidate original schema, complete manifest and deterministic packing.
    digest, rebuilt = pack(row)
    if digest != manifest_digest or {_digest(e) for e in rebuilt} != used:
        raise ValueError("roundtrip mismatch")
    return row


def read_source(conn, day, version):
    """One exact source row, no broad scan or writes."""
    if type(day) is not date or not isinstance(version, str) or not 0 < len(version) <= 128:
        raise ValueError("invalid source identity")
    return conn.execute("""SELECT run_day,version,calculated_at,input_sha,status,report
        FROM bob_intraday_research_daily WHERE run_day=%s AND version=%s""",
        (day,version)).fetchone()


def verify_source(conn, day, version):
    """Read-only format parity check, no target-table or original writes."""
    row = read_source(conn, day, version)
    if row is None:
        return {"status": "source-missing"}
    digest, entries = pack(row)
    reconstructed = unpack(digest, entries)
    if _json(reconstructed[-1]) != _json(row[-1]) or reconstructed[:-1] != tuple(row[:-1]):
        raise ValueError("source roundtrip mismatch")
    return {"status": "roundtrip-confirmed", "entries": len(entries),
            "sourceReportBytes": len(_json(row[-1])),
            "normalizedEntryBytes": sum(len(v.encode("utf-8")) for v in store._entries(entries).values())}


def read_stored(conn, generation, manifest_digest):
    """Reconstruct one exact report from a retained generation, not all history."""
    if type(generation) is not int or generation < 1 or not _hex(manifest_digest):
        raise ValueError("invalid report selection")
    store._require_idle(conn)
    with conn.transaction():
        conn.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY")
        store._limits(conn)
        marker = conn.execute("""SELECT 1 FROM bob_cumulative_report_snapshot_v1
            WHERE family='research' AND generation=%s""", (generation,)).fetchone()
        if not marker:
            return None
        def load(digests):
            rows = conn.execute("""SELECT digest,payload
                FROM bob_cumulative_report_entry_v1
                WHERE family='research' AND first_generation<=%s AND digest=ANY(%s)""",
                (generation,list(digests))).fetchall()
            if {d for d,_ in rows} != set(digests):
                raise ValueError("stored report incomplete")
            result = []
            size = 0
            for digest, raw in rows:
                size += len(raw.encode("utf-8"))
                if size > store.MAX_BATCH_BYTES or hashlib.sha256(raw.encode("utf-8")).hexdigest()!=digest:
                    raise ValueError("stored report integrity mismatch")
                result.append(json.loads(raw))
            return result
        manifests = load([manifest_digest])
        manifest = manifests[0]["record"]
        fields = manifest.get("fields")
        if manifest.get("kind")!="intraday-manifest-v1" or not isinstance(fields,dict) or not 0<len(fields)<=MAX_FIELDS:
            raise ValueError("invalid stored manifest")
        refs = set()
        for values in fields.values():
            if not isinstance(values,list) or not 0<len(values)<=MAX_REPORT//CHUNK_BYTES+1 or not all(_hex(v) for v in values):
                raise ValueError("invalid stored references")
            refs.update(values)
        if manifest_digest in refs or len(refs)>=store.MAX_ENTRIES_PER_BATCH:
            raise ValueError("stored reference budget exceeded")
        return unpack(manifest_digest, manifests + load(refs))
