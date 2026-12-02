"""Private offline proof for the verified encrypted candle evidence archive.

Run in an authorized external local terminal, not on Render or GitHub Actions
with real data. No network, production SQL, R2 upload or key export. Only the
summary of a complete candle-only local roundtrip is emitted.
"""
import argparse
import getpass
import hashlib
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import shutil
import sqlite3
import sys
import tempfile
import time

import bob_offline_key_escrow as escrow
import drive_archive_encryption as encryption
from cloudflare_candle_backup_stage import original_hour_coverage, pages, source_receipt, stage
from cloudflare_candle_history_bundle import pack
from cloudflare_candle_history_r2 import stage_delta_rows, valid_delta_window
from cloudflare_candle_delta import canonical
from cloudflare_candle_snapshot_receipt import SnapshotReceipt, verify_snapshot
from cloudflare_candle_history_receipt import PAGE_LIMIT

def compare_base_history(db, base, *, now, excluded=()):
    """Compare every original through the pinned base's last clock in one backup."""
    expected = base["source"]
    actual = SnapshotReceipt(expected["snapshotId"], now=now)
    cursor = db.execute(
        """SELECT row_json FROM candle_stage WHERE source_key=? AND open_time<=?
           ORDER BY open_time,fingerprint""",
        (base["key"], expected["last"][1]))
    while batch := cursor.fetchmany(PAGE_LIMIT):
        rows = [json.loads(raw) for raw, in batch]
        kept = [r for r in rows if (r["open_time"], r["fingerprint"]) not in excluded]
        if kept:
            actual.add(kept)
    result = actual.result()
    return dict(matches=canonical(result) == canonical(expected),
                rows=result["count"], sha256=result["sha256"],
                throughOpenTime=expected["last"][1])


def stage_base_difference(db, base, comparison, directory, *, now):
    """Retain exact additions only if removing them reproduces the entire pinned base.

    Otherwise preserve the verified source prefix for an offline identity merge.
    Neither output is a published correction manifest.
    """
    key = base["key"]
    last = base["source"]["last"][1]
    extra = comparison["rows"] - base["source"]["count"]
    if 0 < extra <= PAGE_LIMIT:
        latest = db.execute(
            """SELECT row_json FROM candle_stage WHERE source_key=? AND open_time<=?
               ORDER BY json_extract(row_json,'$.recorded_at') DESC,open_time,fingerprint
               LIMIT ?""", (key, last, extra))
        candidates = sorted((json.loads(raw) for raw, in latest),
                            key=lambda row: (row["open_time"], row["fingerprint"]))
        excluded = {(r["open_time"], r["fingerprint"]) for r in candidates}
        if compare_base_history(db, base, now=now, excluded=excluded)["matches"]:
            page, data = pack(candidates, now=now)
            (directory / page["compressedSha256"]).write_bytes(data)
            return {"kind": "verified-additions", "pages": [page]}

    cursor = db.execute(
        """SELECT row_json FROM candle_stage WHERE source_key=? AND open_time<=?
           ORDER BY open_time,fingerprint""", (key, last))
    pages = []
    while batch := cursor.fetchmany(PAGE_LIMIT):
        page, data = pack([json.loads(raw) for raw, in batch], now=now)
        (directory / page["compressedSha256"]).write_bytes(data)
        pages.append(page)
    return {"kind": "source-prefix-for-comparison", "pages": pages}


def prepare_hour_tails(db, stage_result, verified, requests, private_root, *, now):
    """Stage append-only H1 deltas from this verified backup, without any network.

    The base manifests must be pinned to already independently restored R2
    objects. Only open times strictly after each base's last original are
    considered for new pages. Earlier clocks are compared against the pinned
    base. Post-backup data remain a separate check. This function cannot authorize publication or a writer cutover.
    """
    if (not isinstance(requests, list) or not 1 <= len(requests) <= 2
            or verified["snapshotId"] != stage_result["archiveSha256"]
            or verified["count"] != stage_result["rows"]):
        raise ValueError("invalid verified hour-tail request")
    cutoff = datetime.fromisoformat(stage_result["createdAt"])
    if cutoff.utcoffset() != timezone.utc.utcoffset(cutoff):
        raise ValueError("backup creation time not UTC")
    step = 3600000
    end = int(cutoff.timestamp()*1000)//step*step
    keys = set()
    prepared = []
    with tempfile.TemporaryDirectory(prefix="bob-hour-tail-stage-", dir=private_root) as temporary:
        work = Path(temporary)
        for request in requests:
            if not isinstance(request, dict) or set(request) != {"baseManifest", "baseSha256"}:
                raise ValueError("invalid pinned base request")
            base, base_id = request["baseManifest"], request["baseSha256"]
            if (not isinstance(base, dict) or base.get("version") != 1
                    or "delta" in base or base.get("key") not in ("biquote/1h","xaus/1h")
                    or not isinstance(base_id,str)
                    or hashlib.sha256(canonical(base).encode("ascii")).hexdigest() != base_id):
                raise ValueError("pinned H1 base mismatch")
            key = base["key"]
            if key in keys:
                raise ValueError("duplicate source")
            keys.add(key)
            source, pages = base["source"], base["pages"]
            if (not isinstance(pages, list) or not pages
                    or source["first"][0] != key or source["last"][0] != key
                    or pages[0]["sourceReceipt"]["first"] != source["first"]
                    or pages[-1]["sourceReceipt"]["last"] != source["last"]
                    or any(p["sourceReceipt"]["first"][0]!=key or
                           p["sourceReceipt"]["last"][0]!=key for p in pages)
                    or sum(p["sourceReceipt"]["count"] for p in pages) != source["count"]):
                raise ValueError("base source boundary mismatch")
            start = source["last"][1] + step
            if not valid_delta_window(key,base_id,start,end,now):
                raise ValueError("hour-tail interval outside bounded backup")
            rows = [json.loads(r[0]) for r in db.execute(
                """SELECT row_json FROM candle_stage
                   WHERE source_key=? AND open_time>=? AND open_time<?
                   ORDER BY open_time,fingerprint LIMIT 501""",
                (key,start,end)).fetchall()]
            # The append window starts after the base's last original.
            manifest, count = stage_delta_rows(key,base_id,start,end,rows,{},work,now)
            comparison = compare_base_history(db, base, now=now)
            if not comparison["matches"]:
                comparison["difference"] = stage_base_difference(db, base, comparison, work, now=now)
            if manifest is None:
                prepared.append((None, dict(key=key,baseComparison=comparison,rows=0,startOpenTime=start,
                    endOpenTimeExclusive=end,base=base_id)))
                continue
            verified_delta = verify_snapshot(manifest["source"],
                ((page,(work/page["compressedSha256"]).read_bytes())
                 for page in manifest["pages"]),now=now)
            digest = hashlib.sha256(canonical(manifest).encode("ascii")).hexdigest()
            prepared.append((manifest, dict(key=key,baseComparison=comparison,rows=count,manifest=digest,
                sourceDigest=verified_delta["sha256"],startOpenTime=start,
                endOpenTimeExclusive=end,base=base_id)))
        # Preserve only the small verified compressed tails in owner-only storage.
        # Publish no completion receipt until every requested source is staged.
        output = Path(tempfile.mkdtemp(prefix="bob-hour-tail-ready-",dir=private_root))
        try:
            for manifest, info in prepared:
                comparison = info["baseComparison"]
                if "difference" in comparison:
                    diff_dir = output / ("compare-" + info["base"])
                    diff_dir.mkdir(mode=0o700)
                    for page in comparison["difference"]["pages"]:
                        name = page["compressedSha256"]
                        shutil.copyfile(work / name, diff_dir / name)
                if manifest is None:
                    continue
                dest=output/info["manifest"]
                dest.mkdir(mode=0o700)
                for page in manifest["pages"]:
                    name=page["compressedSha256"]
                    with (dest/name).open("xb") as stream:
                        stream.write((work/name).read_bytes())
                with (dest/"manifest.json").open("x",encoding="ascii") as stream:
                    stream.write(canonical(manifest))
            result=dict(status="prepared-local-hour-tails", backupCreatedAt=stage_result["createdAt"],
                        sourceReceiptSha256=verified["sha256"], outputDirectory=str(output),
                        tails=[info for _,info in prepared], remoteUpload=False,
                        earlierClockCorrectionsVerified=all(info["baseComparison"]["matches"] for _, info in prepared),
                        postBackupCoverageVerified=False,
                        writerDrainVerified=False)
            with (output/"receipt.json").open("x",encoding="ascii") as stream:
                stream.write(canonical(result))
        except Exception:
            shutil.rmtree(output)
            raise
        return result


def proof(archive, receipt_path, scratch_root, *, now, hour_request=None,
          hour_tail_request=None):
    """Use the existing authorized recovery root in this local process only."""
    digest = escrow.verified_receipt_digest(receipt_path)
    receipt = json.loads(Path(receipt_path).read_text(encoding="utf-8"))
    expected = receipt.get("restoredResearchRows", {}).get("bob_candle_evidence")
    if (receipt.get("recoveryKeyVerified") is not True
            or receipt.get("evidenceDeleted") is not False
            or type(expected) is not int or not 0 < expected <= 1_000_000):
        raise ValueError("independent candle count or recovery proof unavailable")
    # Do not materialize any plaintext on shared Android storage.
    root = Path(scratch_root).resolve(strict=True)
    if not root.is_dir() or root.stat().st_mode & 0o077:
        raise ValueError("private scratch directory required")
    # Conservative headroom for decrypted ZIP, SQLite and rollback journal.
    if shutil.disk_usage(root).free < max(2*1024**3, expected*16384):
        raise ValueError("insufficient private scratch space")
    with tempfile.TemporaryDirectory(prefix="bob-candle-proof-", dir=root) as tmp:
        plain = Path(tmp)/"original.zip"
        encryption.unseal(archive, plain, digest, recovery=True)
        db = sqlite3.connect(Path(tmp)/"candles.sqlite")
        try:
            db.execute("PRAGMA temp_store=FILE")
            db.execute("PRAGMA cache_size=-8192")
            result = stage(plain, digest, db, now=now)
            if result["rows"] != expected:
                raise ValueError("independent restore row count mismatch")
            source = source_receipt(db, result, now=now)
            # The decrypted ZIP is no longer needed. This removes only our
            # temporary local copy; the original encrypted archive is untouched.
            plain.unlink()
            totals = {"pages": 0, "compressedBytes": 0, "uncompressedBytes": 0}
            def bundles():
                after = None
                for page in pages(db):
                    manifest, compressed = pack(page, now=now, after=after)
                    totals["pages"] += 1
                    totals["compressedBytes"] += len(compressed)
                    totals["uncompressedBytes"] += manifest["uncompressedBytes"]
                    after = manifest["sourceReceipt"]["last"]
                    yield manifest, compressed
            verified = verify_snapshot(source, bundles(), now=now)
            coverage = (original_hour_coverage(db, result, verified, now=now, **hour_request)
                        if hour_request is not None else None)
            tails = (prepare_hour_tails(db,result,verified,hour_tail_request,root,now=now)
                     if hour_tail_request is not None else None)
        finally:
            db.close()
    return dict(status="verified-local-candle-roundtrip",
                archiveSha256=digest, originalRows=expected,
                verifiedRows=verified["count"], snapshotSha256=verified["sha256"],
                **totals, productionDataChanged=False, remoteUpload=False,
                **({"originalHourCoverage": coverage} if coverage is not None else {}),
                **({"hourTailPreparation": tails} if tails is not None else {}))

def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--archive", required=True)
    parser.add_argument("--receipt", required=True)
    parser.add_argument("--scratch-root", required=True)
    parser.add_argument("--escrow", required=True,
                        help="existing locally encrypted offline escrow file")
    parser.add_argument("--hour-coverage-request",
                        help="private JSON with source_key, clocks, manifest and optional deltas")
    parser.add_argument("--hour-tail-request",
                        help="private JSON list with pinned baseManifest and baseSha256 for H1 append-only tails")
    args = parser.parse_args(argv)
    key_name = "BOB_ARCHIVE_RECOVERY_ROOT_TOKEN"
    try:
        if not sys.stdin.isatty():
            raise ValueError("local interactive terminal required")
        if key_name in os.environ:
            raise ValueError("use a fresh local process")
        hour_request = None
        if args.hour_coverage_request:
            with open(args.hour_coverage_request, "rb") as request_file:
                raw = request_file.read(16385)
            if len(raw) > 16384:
                raise ValueError("hour coverage request exceeds bound")
            hour_request = json.loads(raw)
            if (not isinstance(hour_request, dict)
                    or not {"source_key", "clocks", "manifest"} <= hour_request.keys()
                    or set(hour_request) - {"source_key", "clocks", "manifest", "deltas"}):
                raise ValueError("invalid hour coverage request")
        hour_tails = None
        if args.hour_tail_request:
            with open(args.hour_tail_request,"rb") as request_file:
                raw=request_file.read(65537)
            if len(raw)>65536:
                raise ValueError("hour tail request exceeds bound")
            hour_tails=json.loads(raw)
        password = getpass.getpass("Offline escrow passphrase (hidden): ")
        root = escrow.unlock_escrow(args.escrow, password)
        del password
        # Reuse the reviewed unseal function. Never spawn child processes
        # with this in-process environment entry or print the key.
        os.environ[key_name] = root.decode("utf-8")
        del root
        try:
            result = proof(args.archive, args.receipt, args.scratch_root,
                           now=time.time(), hour_request=hour_request,
                           hour_tail_request=hour_tails)
        finally:
            os.environ.pop(key_name, None)
        print(json.dumps(result, sort_keys=True))
        return 0
    except Exception as error:
        print(json.dumps(dict(status="blocked", errorType=type(error).__name__,
                              productionDataChanged=False, remoteUpload=False)))
        return 1

if __name__ == "__main__":
    raise SystemExit(main())
