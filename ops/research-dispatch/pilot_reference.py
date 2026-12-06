"""Prepare a private pilot reference or compare a downloaded Samsung result offline."""
import argparse
from datetime import datetime
import gzip
import hashlib
import json
from pathlib import Path
import re
from zoneinfo import ZoneInfo

LIMIT = 65536


def read_report(path, compressed=False):
    opener = gzip.open if compressed else open
    with opener(path, "rb") as stream:
        data = stream.read(LIMIT + 1)
    if len(data) > LIMIT:
        raise ValueError("report exceeds the daily report limit")
    report = json.loads(data)
    if (not isinstance(report, dict) or report.get("status") != "descriptive_only"
            or report.get("automaticOrder") is not False or not report.get("version")
            or not re.fullmatch(r"[a-f0-9]{64}", report.get("evidence", {}).get("sha256", ""))):
        raise ValueError("complete independent research evidence required")
    return data, report


def canonical(value):
    return json.dumps(value, allow_nan=False, sort_keys=True, separators=(",", ":")).encode()


def calculation(report):
    # These are host measurements and independent legacy-account checks, outside the calculation.
    return {k: v for k, v in report.items() if k not in {"operatingSample", "legacyReview"}}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="action", required=True)
    prepare = sub.add_parser("prepare")
    for name in ("reference", "previous", "output"):
        prepare.add_argument(name, type=Path)
    prepare.add_argument("--pilot-day", required=True)
    prepare.add_argument("--manifest", required=True)
    compare = sub.add_parser("compare")
    for name in ("reference", "seed", "result_gzip"):
        compare.add_argument(name, type=Path)
    compare.add_argument("--seed-sha", required=True)
    args = parser.parse_args()
    raw, ref = read_report(args.reference)
    original_hash = hashlib.sha256(raw).hexdigest()
    if args.action == "prepare":
        day = datetime.strptime(args.pilot_day, "%Y-%m-%d").date()
        as_of = datetime.fromisoformat(ref["archiveEvidence"]["archiveAsOf"].replace("Z", "+00:00"))
        if (as_of.utcoffset() is None or as_of.microsecond or day.weekday() > 4 or
                as_of.astimezone(ZoneInfo("Europe/Zurich")).date() > day or
                not re.fullmatch(r"[a-f0-9]{64}", args.manifest)):
            raise ValueError("invalid calendar day, source clock or original archive manifest")
        with args.previous.open("rb") as source:
            data = source.read(LIMIT + 1)
        if len(data) > LIMIT:
            raise ValueError("previous state exceeds limit")
        previous = json.loads(data)
        if previous is not None and (not isinstance(previous, dict) or
                                     not isinstance(previous.get("forwardReview"), dict)):
            raise ValueError("original forward-review input or documented null required")
        seed = canonical(dict(day=day.isoformat(), cutoff=int(as_of.timestamp()), previous=previous,
                              manifest=args.manifest, referenceReportSha=original_hash))
        if len(seed) > LIMIT:
            raise ValueError("seed exceeds worker limit")
        with args.output.open("xb") as target:
            target.write(seed)
        print("reference-file SHA256", hashlib.sha256(seed).hexdigest())
        return
    with args.seed.open("rb") as handle:
        seed_bytes = handle.read(LIMIT + 1)
    if len(seed_bytes) > LIMIT or hashlib.sha256(seed_bytes).hexdigest() != args.seed_sha:
        raise ValueError("seed digest mismatch")
    seed = json.loads(seed_bytes)
    if seed["referenceReportSha"] != original_hash:
        raise ValueError("reference bytes changed")
    raw_device, device = read_report(args.result_gzip, compressed=True)
    clock = datetime.fromisoformat(device["archiveEvidence"]["archiveAsOf"].replace("Z", "+00:00"))
    if (clock.utcoffset() is None or clock.timestamp() != seed["cutoff"] or
            device["operatingSample"].get("executor") != "samsung" or
            device["operatingSample"].get("runtime") != "bob-handy" or
            canonical(calculation(ref)) != canonical(calculation(device))):
        raise ValueError("cutoff, executor or research result differs")
    print("Report parity verified. Samsung report SHA256", hashlib.sha256(raw_device).hexdigest())


if __name__ == "__main__":
    main()
