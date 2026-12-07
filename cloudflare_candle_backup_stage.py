"""Offline import of candle evidence from an existing verified v3 ZIP backup.

Only the candle evidence COPY members are decoded. No network, production DB,
or archive mutation. The caller supplies an independently verified archive
SHA256 and an isolated scratch SQLite connection; sort on external scratch,
not Render. Historical checkpoint snapshots and post-backup catch-up remain
separate gates. Never use this module as authority to delete source data.
"""
import hashlib
import json
from datetime import datetime, timezone
from pathlib import Path
import re
import zipfile

from cloudflare_candle_history_receipt import HEX64, PAGE_LIMIT, normalized_page, receipt
from cloudflare_candle_snapshot_receipt import SnapshotReceipt
from cloudflare_candle_delta import canonical

TABLE = "bob_candle_evidence"
COLUMNS = {"source_key": "text", "open_time": "bigint", "fingerprint": "text",
           "payload": "jsonb", "recorded_at": "timestamp with time zone"}
MAX_ZIP = 512 * 1024 * 1024
MAX_SEGMENT = 32 * 1024 * 1024
MAX_LINE = 8192

def _sha(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()

def _copy_field(raw):
    # Canonical PostgreSQL COPY text escapes backslash and control characters.
    # Fail closed on NULL, octal/hex or unexpected escape syntax in this
    # narrowly scoped candle schema rather than guessing its original value.
    if raw == b"\\N":
        raise ValueError("NULL candle field")
    if b"\\" not in raw:
        return raw.decode("utf-8", errors="strict")
    mapping = {92:92, 98:8, 102:12, 110:10, 114:13, 116:9, 118:11}
    out = bytearray()
    i = 0
    while i < len(raw):
        if raw[i] == 92:
            i += 1
            if i == len(raw) or raw[i] not in mapping:
                raise ValueError("unexpected COPY escape")
            out.append(mapping[raw[i]])
        else:
            out.append(raw[i])
        i += 1
    return out.decode("utf-8", errors="strict")

def decoded_copy_row(line, columns, *, parse_float=float):
    if not line.endswith(b"\n") or len(line) > MAX_LINE:
        raise ValueError("invalid bounded candle COPY row")
    parts = line[:-1].split(b"\t")
    if len(parts) != len(columns):
        raise ValueError("COPY column mismatch")
    row = dict(zip(columns, map(_copy_field, parts)))
    if not re.fullmatch(r"[0-9]+", row["open_time"]):
        raise ValueError("invalid source clock")
    row["open_time"] = int(row["open_time"])
    # COPY provides the original JSONB text used for the PostgreSQL digest.
    # A Python JSON serialization may remove significant numeric scale.
    payload_text = row["payload"]
    fingerprint_valid = hashlib.sha256(payload_text.encode("utf-8")).hexdigest() == row["fingerprint"]
    row["payload"] = json.loads(payload_text, parse_float=parse_float)
    stamp = datetime.fromisoformat(row["recorded_at"])
    if stamp.tzinfo is None or stamp.utcoffset() != timezone.utc.utcoffset(stamp):
        raise ValueError("source recorded_at not UTC")
    row["recorded_at"] = stamp.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%fZ")
    return row, fingerprint_valid


def _decode(line, columns, *, now):
    row, fingerprint_valid = decoded_copy_row(line, columns)
    return normalized_page([row], now=now)[0], fingerprint_valid

def stage(archive, expected_sha, scratch, *, now):
    """Populate a private, empty scratch table in one rollback-safe transaction."""
    if Path(archive).stat().st_size > MAX_ZIP or _sha(archive) != expected_sha:
        raise ValueError("backup size or independent SHA256 mismatch")
    with zipfile.ZipFile(archive) as z:
        names = z.namelist()
        if len(names) != len(set(names)) or z.getinfo("manifest.json").file_size > 2*1024*1024:
            raise ValueError("unsafe backup manifest")
        manifest = json.loads(z.read("manifest.json"))
        if manifest.get("version") != "bob-evidence-archive-v3":
            raise ValueError("unsupported backup version")
        segments = [x for x in manifest["tables"] if x["name"] == TABLE]
        if not segments or [x["segment"] for x in segments] != list(range(len(segments))):
            raise ValueError("missing or nonconsecutive candle segments")
        if len({x["file"] for x in segments}) != len(segments):
            raise ValueError("duplicate segment")
        if scratch.in_transaction:
            raise ValueError("isolated idle scratch connection required")
        with scratch:
            scratch.execute("BEGIN")
            scratch.execute("""CREATE TABLE candle_stage(source_key TEXT NOT NULL, open_time INTEGER NOT NULL, fingerprint TEXT NOT NULL, row_json TEXT NOT NULL,
                fingerprint_valid INTEGER NOT NULL CHECK(fingerprint_valid IN (0,1)), PRIMARY KEY(source_key,open_time,fingerprint)) WITHOUT ROWID""")
            total = 0
            for seg in segments:
                cols = seg["columns"]
                if (len(cols) != len(COLUMNS) or dict(cols) != COLUMNS
                        or not re.fullmatch(r"[0-9]+\.copy", seg["file"])
                        or z.getinfo(seg["file"]).file_size != seg["bytes"]
                        or not 0 <= seg["bytes"] <= MAX_SEGMENT):
                    raise ValueError("invalid candle segment metadata")
                digest = hashlib.sha256()
                count = size = 0
                with z.open(seg["file"]) as stream:
                    while True:
                        line = stream.readline(MAX_LINE+1)
                        if not line:
                            break
                        row, fingerprint_valid = _decode(line, [c[0] for c in cols], now=now)
                        digest.update(line)
                        size += len(line)
                        count += 1
                        scratch.execute("INSERT INTO candle_stage VALUES(?,?,?,?,?)",
                            (row["source_key"], row["open_time"], row["fingerprint"], canonical(row), fingerprint_valid))
                if (size, count, digest.hexdigest()) != (seg["bytes"], seg["rows"], seg["sha256"]):
                    raise ValueError("source COPY segment verification failed")
                total += count
            if total <= 0:
                raise ValueError("no source candle rows")
    return {"archiveSha256": expected_sha, "createdAt": manifest["createdAt"],
            "rows": total}

def pages(scratch):
    cur = scratch.execute("SELECT row_json FROM candle_stage ORDER BY source_key,open_time,fingerprint")
    while True:
        batch = cur.fetchmany(PAGE_LIMIT)
        if not batch:
            return
        yield [json.loads(r[0]) for r in batch]

def source_receipt(scratch, stage_result, *, now):
    check = SnapshotReceipt(stage_result["archiveSha256"], now=now)
    for page in pages(scratch):
        check.add(page)
    result = check.result()
    if result["count"] != stage_result["rows"]:
        raise ValueError("incomplete staged source")
    return result


def original_hour_coverage(scratch, stage_result, verified_source, *,
                           source_key, clocks, manifest, deltas=(), now):
    """Build exact-clock receipts in the same trusted scratch as stage().

    The original archive's verified creation time is a conservative cutoff.
    These receipts are evidence from that backup, not a live writer-drain proof.
    """
    from offline_bob_hour_archive import HOUR, MAX_MISSING

    created = datetime.fromisoformat(stage_result["createdAt"])
    if created.utcoffset() != timezone.utc.utcoffset(created):
        raise ValueError("backup creation time not UTC")
    as_of = int(created.timestamp() * 1000)
    if (source_key not in ("biquote/1h", "xaus/1h")
            or not isinstance(clocks, (list, tuple))
            or not 0 < len(clocks) <= MAX_MISSING
            or any(type(clock) is not int or clock <= 0 or clock % HOUR
                   or clock + HOUR > as_of for clock in clocks)
            or len(set(clocks)) != len(clocks)
            or max(clocks) - min(clocks) >= 128 * HOUR
            or as_of > now * 1000
            or not isinstance(manifest, str) or not HEX64.fullmatch(manifest)
            or not isinstance(deltas, (list, tuple)) or len(deltas) > 8
            or any(not isinstance(d, str) or not HEX64.fullmatch(d) for d in deltas)
            or len(set(deltas)) != len(deltas)):
        raise ValueError("invalid exact-hour backup request")
    if (verified_source["snapshotId"] != stage_result["archiveSha256"]
            or verified_source["count"] != stage_result["rows"]):
        raise ValueError("verified source does not match staged backup")
    cutoff = datetime.fromtimestamp(as_of / 1000, timezone.utc)
    stamp = cutoff.strftime("%Y-%m-%dT%H:%M:%S.%fZ")
    proofs = {}
    for clock in sorted(clocks):
        rows = scratch.execute(
            """SELECT row_json, fingerprint_valid FROM candle_stage
               WHERE source_key=? AND open_time=?
               ORDER BY fingerprint LIMIT ?""",
            (source_key, clock, PAGE_LIMIT + 1)).fetchall()
        if len(rows) > PAGE_LIMIT:
            raise ValueError("original clock exceeds archive page budget")
        observed = [(row, valid) for raw, valid in rows
                    if (row := json.loads(raw))["recorded_at"] <= stamp]
        proof = receipt([row for row, _ in observed], now=cutoff.timestamp())
        proofs[str(clock)] = {"count": proof["count"], "sha256": proof["sha256"]}
        if len(observed) == 1:
            proofs[str(clock)]["fingerprintValid"] = bool(observed[0][1])
    return dict(version="original-hour-coverage-v1", sourceKey=source_key,
                manifest=manifest, deltas=list(deltas), sourceReceiptSha256=verified_source["sha256"],
                asOfMs=as_of, clocks=proofs)
