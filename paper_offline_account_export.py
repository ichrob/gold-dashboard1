"""Extract original paper ledgers from a verified Bob backup on its owner's device."""
import argparse
import ctypes
import errno
import getpass
import hashlib
import json
import os
from pathlib import Path
import sys
import tempfile
import zipfile

from bob_offline_key_escrow import unlock_escrow, verified_receipt_digest
from drive_archive_encryption import unseal
from evidence_archive import VERSION, MAX_BYTES, SEGMENT_BYTES, digest
from paper_portfolios import names


def publish_export(stage, destination):
    """Publish the finished private ZIP atomically, without replacing an existing file."""
    link = getattr(os, "link", None)
    if link is not None and not hasattr(sys, "getandroidapilevel"):
        link(stage, destination)
        return
    # Android's app sandbox can deny hard links even on a private filesystem.
    libc = ctypes.CDLL(None, use_errno=True)
    rename = getattr(libc, "renameat2", None)
    if rename is None:
        raise OSError(errno.ENOTSUP, "No atomic no-replace operation for export")
    rename.argtypes = [ctypes.c_int, ctypes.c_char_p, ctypes.c_int, ctypes.c_char_p, ctypes.c_uint]
    rename.restype = ctypes.c_int
    at_fdcwd, rename_noreplace = -100, 1
    if rename(at_fdcwd, os.fsencode(stage), at_fdcwd, os.fsencode(destination), rename_noreplace) != 0:
        error = ctypes.get_errno()
        raise OSError(error, os.strerror(error), os.fspath(destination))


def export(archive, receipt, profiles, destination):
    expected = verified_receipt_digest(receipt)
    if archive.stat().st_size > MAX_BYTES or digest(archive) != expected:
        raise ValueError("source archive digest mismatch")
    required = {"bob_independent_intraday_paper", "bob_confirmed_scenario_shadow",
                "bob_model_paper_trial", "bob_paper_products", "bob_rule_learning"}
    for profile in profiles:
        required.update(names(profile).values())
    if not profiles:
        raise ValueError("select the existing profiles to continue")
    with tempfile.TemporaryDirectory(dir=destination.parent) as work:
        stage = Path(work) / "paper.zip"
        with zipfile.ZipFile(archive) as src, zipfile.ZipFile(stage, "x", zipfile.ZIP_DEFLATED) as dst:
            os.chmod(stage, 0o600)
            if len(src.namelist()) != len(set(src.namelist())) or src.getinfo("manifest.json").file_size > 2*1024*1024:
                raise ValueError("invalid source manifest")
            manifest = json.loads(src.read("manifest.json"))
            if manifest["version"] != VERSION:
                raise ValueError("unsupported source archive")
            selected, numbers = [], {}
            for index, item in enumerate(manifest["tables"]):
                table = item["name"]
                if table not in required:
                    continue
                filename = item["file"]
                if (filename != f"{index}.copy" or item["segment"] != numbers.get(table, 0)
                        or src.getinfo(filename).file_size != item["bytes"]
                        or not 0 <= item["bytes"] <= SEGMENT_BYTES):
                    raise ValueError("unexpected paper segment")
                numbers[table] = item["segment"] + 1
                count, sha = 0, hashlib.sha256()
                with src.open(filename) as reader, dst.open(filename, "w") as writer:
                    for block in iter(lambda: reader.read(1024*1024), b""):
                        sha.update(block)
                        count += block.count(b"\n")
                        writer.write(block)
                if sha.hexdigest() != item["sha256"] or count != item["rows"]:
                    raise ValueError("paper segment did not match source proof")
                selected.append(item)
            if set(numbers) != required:
                raise ValueError("required original paper tables missing: "+", ".join(sorted(required-set(numbers))))
            dst.writestr("manifest.json", json.dumps(dict(version="bob-paper-handoff-v1",
                         sourceSha256=expected, sourceCreatedAt=manifest["createdAt"],
                         profiles=sorted(set(profiles)), tables=selected), sort_keys=True))
        publish_export(stage, destination)
    return len(selected)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("archive", type=Path)
    parser.add_argument("receipt", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("profiles", nargs="+")
    parser.add_argument("--escrow", type=Path, help="local encrypted vault when supplying encrypted archive")
    args = parser.parse_args()
    if args.escrow:
        with tempfile.TemporaryDirectory(dir=args.output.parent) as work:
            clear = Path(work) / "verified.zip"
            root = unlock_escrow(args.escrow, getpass.getpass("Lokale Tresor-Passphrase: "))
            key = "BOB_ARCHIVE_RECOVERY_ROOT_TOKEN"
            previous = os.environ.get(key)
            try:
                os.environ[key] = root.decode("utf-8")
                unseal(args.archive, clear, verified_receipt_digest(args.receipt), recovery=True)
            finally:
                if previous is None:
                    os.environ.pop(key, None)
                else:
                    os.environ[key] = previous
            count = export(clear, args.receipt, args.profiles, args.output)
    else:
        count = export(args.archive, args.receipt, args.profiles, args.output)
    print(f"Verified {count} original paper segments")


if __name__ == "__main__":
    main()
