"""Offline HistData Generic ASCII XAU/USD M1 import; no downloads or calendar fabrication.

Only owner-acquired files and independently supplied original hashes. Retain
original archives privately; this normalized bid series is a research proxy.
"""
import argparse
import gzip
import json
import math
import os
import re
import tempfile
import zipfile
from datetime import datetime, timedelta, timezone
from decimal import Decimal, InvalidOperation
from pathlib import Path

from bob_long_history_audit import digest

SOURCE = "histdata-ascii-m1-xauusd-bid"
EST = timezone(timedelta(hours=-5))
MAX_FILES = 80
MAX_FILE_BYTES = 80 * 1024 * 1024
MAX_ROWS = 3_000_000
MAX_LINE = 256
NAME = re.compile(r"DAT_ASCII_XAUUSD_M1_(\d{4})(\d{2})?\.csv", re.ASCII)
STAMP = re.compile(r"\d{8} \d{4}00", re.ASCII)
NUMBER = re.compile(r"\d{1,12}(?:\.\d{1,12})?", re.ASCII)


def guard():
    if any(k in os.environ for k in ("RENDER", "RENDER_SERVICE_ID", "RENDER_EXTERNAL_URL")):
        raise ValueError("external executor required; no Render fallback")


def convert_row(raw, period):
    parts = raw.decode("ascii").rstrip("\r\n").split(";")
    if len(parts) != 6 or not STAMP.fullmatch(parts[0]):
        raise ValueError("expected Generic ASCII M1 row")
    stamp = datetime.strptime(parts[0], "%Y%m%d %H%M%S").replace(tzinfo=EST)
    if stamp.strftime("%Y%m%d")[:len(period)] != period:
        raise ValueError("row outside named source period")
    if any(not NUMBER.fullmatch(p) for p in parts[1:]):
        raise ValueError("invalid numeric source fields")
    try:
        o,h,l,c,v = map(Decimal, parts[1:])
    except InvalidOperation as exc:
        raise ValueError("invalid decimal") from exc
    if not 0 < l <= min(o,c) <= max(o,c) <= h or v < 0:
        raise ValueError("invalid source OHLC or volume")
    prices = [float(x) for x in (o,h,l,c)]
    if not all(math.isfinite(x) and x > 0 for x in prices):
        raise ValueError("invalid float conversion")
    return dict(instrument="XAU/USD", source=SOURCE,
                openTime=int(stamp.timestamp())*1000, isOpen=False,
                estimated=False, open=prices[0], high=prices[1],
                low=prices[2], close=prices[3], quoteSide="bid",
                sourceTime=parts[0], sourceTimezone="UTC-05:00-fixed",
                sourceOHLC=parts[1:5], sourceVolumeRaw=parts[5])


def rows(stream, member):
    match = NAME.fullmatch(member)
    if not match:
        raise ValueError("expected named XAUUSD M1 Generic ASCII CSV")
    period = "".join(x for x in match.groups() if x)
    if len(period) == 6 and not 1 <= int(period[4:]) <= 12:
        raise ValueError("invalid source month")
    count = size = 0
    while True:
        raw = stream.readline(MAX_LINE+1)
        if not raw:
            break
        count += 1
        size += len(raw)
        if len(raw) > MAX_LINE or size > MAX_FILE_BYTES or count > 530_000:
            raise ValueError("source file budget exceeded")
        yield convert_row(raw,period)
    if not count:
        raise ValueError("empty source file")


def source_rows(stream, name):
    if name.endswith(".csv"):
        yield from rows(stream,name)
    elif name.endswith(".zip"):
        with zipfile.ZipFile(stream) as archive:
            members = archive.infolist()
            if len(members)>16 or sum(m.file_size for m in members)>MAX_FILE_BYTES:
                raise ValueError("archive budget exceeded")
            candidates = [m for m in members if NAME.fullmatch(m.filename)]
            if len(candidates)!=1:
                raise ValueError("exactly one named XAUUSD M1 CSV required")
            if any(m.filename.lower().endswith(".csv") and m != candidates[0] for m in members):
                raise ValueError("ambiguous extra CSV")
            with archive.open(candidates[0]) as original:
                yield from rows(original,candidates[0].filename)
    else:
        raise ValueError("CSV or ZIP source required")


def convert(inputs, output, *, start, end):
    guard()
    if (type(start) is not int or type(end) is not int or
            not 0 <= start < end or start%60000 or end%60000 or
            end > int(datetime.now(timezone.utc).timestamp())//60*60000):
        raise ValueError("past UTC minute bounds required")
    if not 1 <= len(inputs) <= MAX_FILES:
        raise ValueError("bounded input list required")
    output = Path(output)
    if output.suffix != ".gz" or output.exists():
        raise ValueError("new gzip output path required")
    last = first = None
    total = included = 0
    evidence = []
    # Publish only after successful parsing, hash verification and compression.
    # No archive extraction, no deletion of original data, no overwrite.
    temp = tempfile.NamedTemporaryFile(dir=output.parent, delete=False)
    try:
        with temp:
            with gzip.GzipFile(fileobj=temp, filename="", mode="wb", mtime=0) as gz:
                for path, expected in inputs:
                    path=Path(path)
                    if not re.fullmatch(r"[0-9a-f]{64}",expected):
                        raise ValueError("independent input SHA-256 required")
                    with path.open("rb") as stream:
                        if os.fstat(stream.fileno()).st_size > MAX_FILE_BYTES:
                            raise ValueError("input byte budget exceeded")
                        if digest(stream)!=expected:
                            raise ValueError("input SHA-256 mismatch")
                        n=0
                        for row in source_rows(stream,path.name):
                            t=row["openTime"]
                            if last is not None and t<=last:
                                raise ValueError("duplicate or unordered source minute")
                            last=t
                            total+=1
                            n+=1
                            if total>MAX_ROWS:
                                raise ValueError("total row budget exceeded")
                            if start<=t<end:
                                first=t if first is None else first
                                included+=1
                                gz.write(json.dumps(row,sort_keys=True,separators=(",",":"),
                                                    allow_nan=False).encode()+b"\n")
                        if digest(stream)!=expected:
                            raise ValueError("source changed during import")
                    evidence.append(dict(file=path.name,sha256=expected,rows=n))
            temp.flush()
            os.fsync(temp.fileno())
        if not included:
            raise ValueError("no observations within requested period")
        with open(temp.name,"rb") as stream:
            outsha=digest(stream)
        os.link(temp.name,output)
    finally:
        Path(temp.name).unlink(missing_ok=True)
    return dict(status="normalized_bid_proxy",source=SOURCE,inputs=evidence,
                start=start,endExclusive=end,sourceRows=total,bars=included,
                firstOpenTime=first,candleSha256=outsha,calendarGenerated=False,
                rightsVerified=False,fullHistoryAccepted=False,
                productNetValidated=False,volumeUsable=False,liveRuleChanged=False,
                automaticOrder=False)


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--input",nargs=2,action="append",required=True,
                   metavar=("LOCAL_FILE","SHA256"))
    p.add_argument("--output",required=True)
    p.add_argument("--start",type=int,required=True)
    p.add_argument("--end",type=int,required=True)
    a=p.parse_args()
    print(json.dumps(convert(a.input,a.output,start=a.start,end=a.end),
                     sort_keys=True,allow_nan=False))

if __name__ == "__main__":
    main()
