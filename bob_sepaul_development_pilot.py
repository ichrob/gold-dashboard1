"""One bounded external development pilot with a publicly licensed CFD bid dataset.

Not a five-year coverage proof or an executable spot/KO portfolio. No network
in this module; immutable source download belongs to the isolated CI pilot.
"""
import argparse
import csv
import json
import math
import os
import re
import zipfile
from datetime import datetime, timezone
from pathlib import PurePosixPath

import bob_long_history_segments as segments
from bob_long_history_audit import digest

SOURCE = "sepaul-otc-cfd-bid-cc-by-4.0"
UPSTREAM = "8a133f5bf704babc4633ed76afb4e9a85aa184ae"
SHA256 = "ef24df726a5bf132f2e481bbb2b68a0a2fc446399a4129607ada50f1252dc2c8"
ARCHIVE_BYTES = 48_425_825
ROW_COUNT = 2_032_041
FIRST = "2021-01-03 23:05:00"
LAST = "2026-10-01 14:56:00"
START = "2022-01-03 00:00:00"
END = "2022-01-08 00:00:00"
HEADER = ["time","open","high","low","close","tick_volume","spread","real_volume"]
TIME = re.compile(r"\d{4}-\d{2}-\d{2} \d{2}:\d{2}:00", re.ASCII)


def guard():
    if any(k in os.environ for k in ("RENDER","RENDER_SERVICE_ID","RENDER_EXTERNAL_URL")):
        raise ValueError("external executor required")


def inspect(stream, expected_sha, expected_bytes, expected_rows, first, last):
    guard()
    if os.fstat(stream.fileno()).st_size != expected_bytes or digest(stream)!=expected_sha:
        raise ValueError("source archive size or hash mismatch")
    sample = []
    count = gaps = 0
    first_seen = previous = None
    with zipfile.ZipFile(stream) as archive:
        entries = archive.infolist()
        if len(entries)>32 or sum(x.file_size for x in entries)>600_000_000:
            raise ValueError("archive budget exceeded")
        matches=[x for x in entries if PurePosixPath(x.filename).name=="xauusd_m1.csv"]
        if len(matches)!=1:
            raise ValueError("exactly one published M1 member required")
        with archive.open(matches[0]) as f:
            header=f.readline(513)
            if len(header)>512 or next(csv.reader([header.decode("utf-8-sig").strip()]))!=HEADER:
                raise ValueError("unexpected CSV header")
            while True:
                raw=f.readline(513)
                if not raw:
                    break
                if len(raw)>512:
                    raise ValueError("row too long")
                count+=1
                if count>expected_rows:
                    raise ValueError("row count exceeds manifest")
                fields=next(csv.reader([raw.decode("ascii").strip()]))
                if len(fields)!=8 or not TIME.fullmatch(fields[0]):
                    raise ValueError("bad M1 CSV row")
                stamp=fields[0]
                now=datetime.fromisoformat(stamp).replace(tzinfo=timezone.utc)
                t=int(now.timestamp())*1000
                if previous is not None:
                    if t<=previous:
                        raise ValueError("non-increasing minute")
                    gaps+=t-previous>60000
                previous=t
                first_seen=stamp if first_seen is None else first_seen
                o,h,l,c=map(float,fields[1:5])
                if not all(math.isfinite(v) and v>0 for v in (o,h,l,c)) or not l<=min(o,c)<=max(o,c)<=h:
                    raise ValueError("invalid OHLC")
                if any(not v.isascii() or not v.isdigit() for v in fields[5:]) or int(fields[7])!=0:
                    raise ValueError("unexpected volume/spread fields")
                if START<=stamp<END:
                    if len(sample)>=7200:
                        raise ValueError("pilot row budget exceeded")
                    sample.append(dict(instrument="XAU/USD",source=SOURCE,openTime=t,
                                       open=o,high=h,low=l,close=c,isOpen=False,estimated=False))
    if count!=expected_rows or first_seen!=first or stamp!=last or digest(stream)!=expected_sha:
        raise ValueError("manifest coverage or integrity mismatch")
    if not sample:
        raise ValueError("no development sample")
    return sample,dict(source=SOURCE,sha256=expected_sha,sourceRows=count,
                       firstAt=first_seen,lastAt=stamp,observedGapTransitions=gaps,
                       sampleBars=len(sample),sampleStart=START,sampleEndExclusive=END,
                       independentCalendarVerified=False,fullHistoryAccepted=False)


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("archive")
    a=p.parse_args()
    with open(a.archive,"rb") as f:
        sample,proof=inspect(f,SHA256,ARCHIVE_BYTES,ROW_COUNT,FIRST,LAST)
    report=segments.score(iter(sample),"development")
    out=dict(status="development_cfd_proxy_pilot_only",sourceProof=proof,
             attribution="Sepaul Research, Empirical Market Datasets, CC BY 4.0",
             sourceUrl="https://github.com/sepaulresearch/market-datasets",
             upstreamCommit=UPSTREAM,
             report=report,holdoutScored=False,productNetValidated=False,
             liveRuleChanged=False,automaticOrder=False)
    print(json.dumps(out,sort_keys=True,allow_nan=False))


if __name__=="__main__":
    main()
