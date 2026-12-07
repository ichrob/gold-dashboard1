"""Bounded offline bridge from the shared, pinned CFD ZIP to AURUM's 2022 pilot.
No download, database, Render, live signals or holdout price evaluation.
"""
import argparse
import csv
import hashlib
import json
import math
import os
from pathlib import Path, PurePosixPath
import re
import subprocess
import tempfile
import zipfile
from dataclasses import dataclass
from datetime import datetime, timezone

SOURCE = "sepaul-otc-cfd-bid-cc-by-4.0"
START, END = "2022-01-01 00:00:00", "2023-01-01 00:00:00"
HEADER = ["time", "open", "high", "low", "close", "tick_volume", "spread", "real_volume"]
STAMP = re.compile(r"\d{4}-\d{2}-\d{2} \d{2}:\d{2}:00", re.ASCII)
MAX_ROWS = 600_000

@dataclass(frozen=True)
class Manifest:
    sha256: str
    size: int
    rows: int
    first: str
    last: str

PIN = Manifest("ef24df726a5bf132f2e481bbb2b68a0a2fc446399a4129607ada50f1252dc2c8", 48_425_825, 2_032_041,
               "2021-01-03 23:05:00", "2026-10-01 14:56:00")


def guard():
    if any(k in os.environ for k in ("RENDER", "RENDER_SERVICE_ID", "RENDER_EXTERNAL_URL")):
        raise ValueError("external executor required")


def digest(stream):
    stream.seek(0)
    h = hashlib.sha256()
    for chunk in iter(lambda: stream.read(1024 * 1024), b""):
        h.update(chunk)
    stream.seek(0)
    return h.hexdigest()


def stream_sample(stream, emit, manifest=PIN, regularized=False):
    guard()
    if type(regularized) is not bool:
        raise ValueError('explicit boolean regularized mode required')
    end = '2025-01-01 00:00:00' if regularized else END
    row_limit = 1_500_000 if regularized else MAX_ROWS
    if os.fstat(stream.fileno()).st_size != manifest.size or digest(stream) != manifest.sha256:
        raise ValueError("source archive size/hash mismatch")
    count = selected = 0
    first = previous = None
    with zipfile.ZipFile(stream) as z:
        entries = z.infolist()
        if len(entries) > 32 or sum(e.file_size for e in entries) > 600_000_000:
            raise ValueError("archive budget exceeded")
        members = [e for e in entries if PurePosixPath(e.filename).name == "xauusd_m1.csv"]
        if len(members) != 1 or members[0].is_dir():
            raise ValueError("exactly one M1 member required")
        with z.open(members[0]) as f:
            raw = f.readline(513)
            if len(raw) > 512 or next(csv.reader([raw.decode("utf-8-sig").strip()])) != HEADER:
                raise ValueError("unexpected CSV header")
            while (raw := f.readline(513)):
                count += 1
                if len(raw) > 512 or count > manifest.rows:
                    raise ValueError("source row budget exceeded")
                fields = next(csv.reader([raw.decode("ascii").strip()], strict=True))
                if len(fields) != 8 or not STAMP.fullmatch(fields[0]):
                    raise ValueError("invalid timestamp/schema")
                stamp = fields[0]
                t = int(datetime.fromisoformat(stamp).replace(tzinfo=timezone.utc).timestamp()) * 1000
                if previous is not None and stamp <= previous:
                    raise ValueError("source minute order/duplicate")
                first = stamp if first is None else first
                previous = stamp
                # Outside the fixed selected development/validation range, check chronology/schema only.
                if not START <= stamp < end:
                    continue
                o, h, l, c = map(float, fields[1:5])
                if not all(math.isfinite(v) and v > 0 for v in (o,h,l,c)) or not l <= min(o,c) <= max(o,c) <= h:
                    raise ValueError("invalid development OHLC")
                if any(not v.isascii() or not v.isdigit() for v in fields[5:]) or int(fields[7]) != 0:
                    raise ValueError("unexpected volume/spread fields")
                selected += 1
                if selected > row_limit:
                    raise ValueError("development budget exceeded")
                emit(dict(instrument="XAU/USD", source=SOURCE, openTime=t, open=o, high=h, low=l, close=c,
                          isOpen=False, estimated=False))
    if count != manifest.rows or first != manifest.first or previous != manifest.last or not selected or digest(stream) != manifest.sha256:
        raise ValueError("source manifest or sample mismatch")
    return dict(sha256=manifest.sha256, archiveBytes=manifest.size, archiveRows=count, sampleRows=selected,
                source=SOURCE, sourceCommit="8a133f5bf704babc4633ed76afb4e9a85aa184ae", license="CC BY 4.0",
                sampleStart=START, sampleEndExclusive=end, observedAvailabilityVerified=False,
                independentCalendarVerified=False, holdoutScored=False)


NODE = """
import {createInterface} from 'node:readline';
import {runModeledPilot} from './aurum_cfd_development.mjs';
async function* rows(){
  for await(const line of createInterface({input:process.stdin,crlfDelay:Infinity})){
    if(line.length>1024)throw Error('input line budget');
    yield JSON.parse(line);
  }
}
const result=await runModeledPilot(rows());
process.stdout.write(JSON.stringify(result));
"""


def run(archive_path, diagnostics=False, regularized=False):
    guard()
    if type(diagnostics) is not bool or type(regularized) is not bool or diagnostics and regularized:
        raise ValueError("explicit mutually exclusive research modes required")
    node = NODE if not diagnostics else NODE.replace("import {runModeledPilot} from './aurum_cfd_development.mjs';", "import {diagnose as runModeledPilot} from './aurum_cfd_diagnostics.mjs';")
    expected_status = "development_cfd_bid_diagnostics_only" if diagnostics else "development_cfd_bid_modeled_timing_only"
    if regularized:
        node = NODE.replace("import {runModeledPilot} from './aurum_cfd_development.mjs';", "import {runRegularized as runModeledPilot} from './aurum_regularized.mjs';")
        expected_status = "development_cfd_bid_regularized_only"
    # Keep the archive open for both checksum checks and streaming; no extracted archive copy.
    with open(archive_path, "rb") as stream, tempfile.TemporaryFile() as output:
        p = subprocess.Popen(["node", "--max-old-space-size=128", "--input-type=module", "-e", node],
                             cwd=Path(__file__).resolve().parent, stdin=subprocess.PIPE, stdout=output,
                             text=True, encoding="utf-8")
        try:
            def emit(row):
                p.stdin.write(json.dumps(row, separators=(",", ":"), allow_nan=False) + "\n")
            proof = stream_sample(stream, emit, regularized=regularized)
            p.stdin.close()
            if p.wait(timeout=120) != 0:
                raise ValueError("pilot failed")
            if output.tell() > 1_000_000:
                raise ValueError("report budget exceeded")
            output.seek(0)
            result = json.load(output)
            if (result.get("sourceRowsRead") != proof["sampleRows"] or result.get("source") != SOURCE
                    or result.get("status") != expected_status
                    or result.get("productionEligible") is not False or result.get("holdoutScored") is not False
                    or result.get("action") != "WAIT"):
                raise ValueError("pilot result provenance mismatch")
            return dict(status="development_only", sourceProof=proof, report=result,
                        attribution="Sepaul Research, Empirical Market Datasets, CC BY 4.0",
                        sourceUrl="https://github.com/sepaulresearch/market-datasets")
        except BaseException:
            p.kill()
            p.wait()
            raise
        finally:
            if not p.stdin.closed:
                p.stdin.close()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("archive", help="existing pinned shared ZIP; no network requests")
    modes = parser.add_mutually_exclusive_group()
    modes.add_argument("--diagnostics", action="store_true", help="fixed 2022 exploratory cost and forecast diagnostics only")
    modes.add_argument("--regularized", action="store_true", help="frozen 2022 H1 fit, 2022 H2 and 2023–24 research only")
    args = parser.parse_args()
    print(json.dumps(run(args.archive, diagnostics=args.diagnostics, regularized=args.regularized), allow_nan=False, sort_keys=True))
