"""Private offline proof for the verified encrypted candle evidence archive.

Run in an authorized external local terminal, not on Render or GitHub Actions
with real data. No network, production SQL, R2 upload or key export. Only the
summary of a complete candle-only local roundtrip is emitted.
"""
import argparse
import getpass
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
from cloudflare_candle_backup_stage import stage, pages, source_receipt
from cloudflare_candle_history_bundle import pack
from cloudflare_candle_snapshot_receipt import verify_snapshot

def proof(archive, receipt_path, scratch_root, *, now):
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
        finally:
            db.close()
    return dict(status="verified-local-candle-roundtrip",
                archiveSha256=digest, originalRows=expected,
                verifiedRows=verified["count"], snapshotSha256=verified["sha256"],
                **totals, productionDataChanged=False, remoteUpload=False)

def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--archive", required=True)
    parser.add_argument("--receipt", required=True)
    parser.add_argument("--scratch-root", required=True)
    parser.add_argument("--escrow", required=True,
                        help="existing locally encrypted offline escrow file")
    args = parser.parse_args(argv)
    key_name = "BOB_ARCHIVE_RECOVERY_ROOT_TOKEN"
    try:
        if not sys.stdin.isatty():
            raise ValueError("local interactive terminal required")
        if key_name in os.environ:
            raise ValueError("use a fresh local process")
        password = getpass.getpass("Offline escrow passphrase (hidden): ")
        root = escrow.unlock_escrow(args.escrow, password)
        del password
        # Reuse the reviewed unseal function. Never spawn child processes
        # with this in-process environment entry or print the key.
        os.environ[key_name] = root.decode("utf-8")
        del root
        try:
            result = proof(args.archive, args.receipt, args.scratch_root, now=time.time())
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
