"""Read-only real report archive pilot. No upload, delete or database operations.

Only independently receipted, locally available plaintext evidence v3 ZIPs.
Keep PostgreSQL COPY values as exact text (including escapes and numerics).
"""
import argparse
from collections import defaultdict
import hashlib
import json
from pathlib import Path
import re
import zipfile

import report_content_delta_preview as codec

TARGETS = {
    "bob_improvement_daily": "payload",
    "bob_improvement_protocol": "payload",
    "bob_improvement_release_dossiers": "payload",
    "bob_improvement_reviews": "payload",
    "bob_research_priorities": "payload",
    "bob_source_reliability": "payload",
    "bob_strategy_lab_daily": "report",
    "bob_youtube_feed_archive": "items",
}
SCOPE = "reviewed-evidence-tables-not-full-database-backup"
MAX_ARCHIVE = 512 * 1024**2
MAX_MANIFEST = 4 * 1024**2
MAX_ARCHIVES = 16


def sha(data):
    return hashlib.sha256(data).hexdigest()


def read_member(z, name, size, limit):
    info = z.getinfo(name)
    if type(size) is not int or not 0 <= size <= limit or info.file_size != size:
        raise ValueError("Member size mismatch or budget exceeded")
    with z.open(info) as stream:
        raw = stream.read(size + 1)
    if len(raw) != size:
        raise ValueError("Member byte mismatch")
    return raw


def scan(pairs):
    if not 1 <= len(pairs) <= MAX_ARCHIVES:
        raise ValueError("Archive count outside budget")
    groups = defaultdict(list)
    descriptors, seen = {}, set()
    total = 0
    for archive_path, receipt_path in pairs:
        archive_path, receipt_path = Path(archive_path), Path(receipt_path)
        if not 0 < archive_path.stat().st_size <= MAX_ARCHIVE or receipt_path.stat().st_size > MAX_MANIFEST:
            raise ValueError("Archive or receipt outside size budget")
        receipt = codec.parse_json(receipt_path.read_bytes())
        with archive_path.open("rb") as stream:
            digest = hashlib.file_digest(stream, "sha256").hexdigest()
        if (receipt.get("archiveSha256") != digest or digest in seen
                or receipt.get("remoteDownloadVerified") is not True
                or receipt.get("restoreVerified") is not True
                or receipt.get("scope") != SCOPE):
            raise ValueError("Independent original receipt mismatch")
        seen.add(digest)
        with zipfile.ZipFile(archive_path) as z:
            names = z.namelist()
            if len(names) > 4096 or len(names) != len(set(names)):
                raise ValueError("Invalid archive members")
            manifest = codec.parse_json(read_member(z, "manifest.json",
                                        z.getinfo("manifest.json").file_size, MAX_MANIFEST))
            if manifest.get("version") != "bob-evidence-archive-v3" or manifest.get("scope") != SCOPE:
                raise ValueError("Unsupported original archive")
            for segment in manifest["tables"]:
                table = segment["name"]
                if table not in TARGETS:
                    continue
                name, columns = segment["file"], segment["columns"]
                if not re.fullmatch(r"[0-9]+\.copy", name) or (digest, name) in descriptors:
                    raise ValueError("Invalid report segment identity")
                names = [c[0] for c in columns]
                if len(names) != len(set(names)) or TARGETS[table] not in names:
                    raise ValueError("Unsupported report columns")
                index = names.index(TARGETS[table])
                if columns[index][1] not in ("json", "jsonb", "text"):
                    raise ValueError("Unsupported report content type")
                raw = read_member(z, name, segment["bytes"], codec.MAX_INPUT-total)
                total += len(raw)
                if sha(raw) != segment["sha256"] or (raw and not raw.endswith(b"\n")):
                    raise ValueError("Original report segment digest mismatch")
                lines = raw.split(b"\n")[:-1]
                if len(lines) != segment["rows"]:
                    raise ValueError("Original report row count mismatch")
                descriptors[(digest, name)] = (table, index, len(names), len(lines), sha(raw))
                schema = sha(codec.canonical([manifest["version"], table, columns]))
                for ordinal, line in enumerate(lines):
                    values = line.decode("utf-8").split("\t")
                    if len(values) != len(names):
                        raise ValueError("Original COPY width mismatch")
                    version = values[names.index("version")] if "version" in names else None
                    context = {"archive": digest, "member": name, "ordinal": ordinal,
                               "otherValues": values[:index] + values[index+1:]}
                    groups[table].append({"reportType": table,
                        "schemaVersion": schema + ":" + sha(codec.canonical(version)),
                        "context": context, "content": values[index]})
    return groups, descriptors


def preview(pairs):
    groups, descriptors = scan(pairs)
    restored = defaultdict(list)
    results = {}
    for table, records in sorted(groups.items()):
        blob, result = codec.select_storage(records)
        results[table] = result
        for record in codec.restore_storage(blob, result["canonicalSourceSha256"]):
            c = record["context"]
            key = (c["archive"], c["member"])
            expected_table, index, width, _, _ = descriptors[key]
            if expected_table != table or record["reportType"] != table:
                raise ValueError("Restored report table mismatch")
            values = c["otherValues"][:index] + [record["content"]] + c["otherValues"][index:]
            if len(values) != width:
                raise ValueError("Restored COPY width mismatch")
            restored[key].append((c["ordinal"], ("\t".join(values)+"\n").encode("utf-8")))
    for key, (_, _, _, count, expected) in descriptors.items():
        lines = sorted(restored[key])
        if [i for i, _ in lines] != list(range(count)) or sha(b"".join(v for _,v in lines)) != expected:
            raise ValueError("Byte-exact COPY reconstruction failed")
    return dict(categories=results, reportSegments=len(descriptors),
                records=sum(r["records"] for r in results.values()),
                uniqueContents=sum(r["uniqueContents"] for r in results.values()),
                gzipBytesBefore=sum(r["gzipBytesBefore"] for r in results.values()),
                selectedGzipBytes=sum(r["selectedGzipBytes"] for r in results.values()),
                selectedGzipNetBytes=sum(r["selectedGzipNetBytes"] for r in results.values()),
                originalCopyBytesVerified=True, remoteRestoreVerified=False,
                deletionPermitted=False, physicalBytesFreed=0)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--archive", action="append", nargs=2, required=True,
                        metavar=("ZIP", "RECEIPT"))
    args = parser.parse_args()
    print(json.dumps(preview(args.archive), sort_keys=True))
