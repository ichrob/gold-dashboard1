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

from cloudflare_candle_history_receipt import normalized_page, PAGE_LIMIT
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

def _decode(line, columns, *, now):
    if not line.endswith(b"\n") or len(line) > MAX_LINE:
        raise ValueError("invalid bounded candle COPY row")
    parts = line[:-1].split(b"\t")
    if len(parts) != len(columns):
        raise ValueError("COPY column mismatch")
    row = dict(zip(columns, map(_copy_field, parts)))
    if not re.fullmatch(r"[0-9]+", row["open_time"]):
        raise ValueError("invalid source clock")
    row["open_time"] = int(row["open_time"])
    row["payload"] = json.loads(row["payload"])
    stamp = datetime.fromisoformat(row["recorded_at"])
    if stamp.tzinfo is None or stamp.utcoffset() != timezone.utc.utcoffset(stamp):
        raise ValueError("source recorded_at not UTC")
    row["recorded_at"] = stamp.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%fZ")
    return normalized_page([row], now=now)[0]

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
            scratch.execute("CREATE TABLE candle_stage(source_key TEXT NOT NULL, open_time INTEGER NOT NULL, fingerprint TEXT NOT NULL, row_json TEXT NOT NULL, PRIMARY KEY(source_key,open_time,fingerprint)) WITHOUT ROWID")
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
                        row = _decode(line, [c[0] for c in cols], now=now)
                        digest.update(line)
                        size += len(line)
                        count += 1
                        scratch.execute("INSERT INTO candle_stage VALUES(?,?,?,?)",
                            (row["source_key"], row["open_time"], row["fingerprint"], canonical(row)))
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
