"""External-only streaming XAU/USD history/calendar comparison; no I/O to network or DB."""
import argparse
import gzip
import hashlib
import json
import math
import os
from collections import Counter
from datetime import datetime, timezone
from itertools import zip_longest

MINUTE = 60000
MAX_ROWS = 3_000_000
MAX_LINE = 8192


def digest(stream):
    stream.seek(0)
    h = hashlib.sha256()
    for chunk in iter(lambda: stream.read(65536), b""):
        h.update(chunk)
    stream.seek(0)
    return h.hexdigest()


def lines(stream):
    with gzip.GzipFile(fileobj=stream) as zipped:
        while True:
            raw = zipped.readline(MAX_LINE + 1)
            if not raw:
                break
            if len(raw) > MAX_LINE:
                raise ValueError("oversized record")
            yield raw


def audit(candles, calendar, *, candle_sha, calendar_sha, source, start, end):
    if any(k in os.environ for k in ("RENDER", "RENDER_SERVICE_ID", "RENDER_EXTERNAL_URL")):
        raise ValueError("external executor required; no Render fallback")
    if not source or type(start) is not int or type(end) is not int or not 0 <= start < end or start % MINUTE or end % MINUTE:
        raise ValueError("explicit source and minute-aligned UTC bounds required")
    counts = Counter()
    last = None
    with open(candles, "rb") as a, open(calendar, "rb") as b:
        if digest(a) != candle_sha or digest(b) != calendar_sha:
            raise ValueError("input digest mismatch")
        for index, (row, minute) in enumerate(zip_longest(lines(a), lines(b)), 1):
            if index > MAX_ROWS:
                raise ValueError("row budget exceeded")
            if row is None or minute is None:
                raise ValueError("calendar and candle lengths differ")
            expected = json.loads(minute)
            candle = json.loads(row)
            t = candle.get("openTime")
            if (type(expected) is not int or type(t) is not int or t != expected
                    or not start <= t < end or t % MINUTE
                    or (last is not None and t <= last)):
                raise ValueError("missing, extra, duplicate or out-of-order minute")
            if (candle.get("instrument") != "XAU/USD" or candle.get("source") != source
                    or candle.get("isOpen") is not False or candle.get("estimated") is True
                    or candle.get("providerIsOpen") is True):
                raise ValueError("original closed single-source candles required")
            o, h, l, c = [candle.get(k) for k in ("open", "high", "low", "close")]
            if not all(type(v) in (int, float) and math.isfinite(v) and v > 0 for v in (o, h, l, c)) or not l <= min(o,c) <= max(o,c) <= h:
                raise ValueError("invalid OHLC")
            year = datetime.fromtimestamp(t/1000, timezone.utc).year
            counts[str(year)] += 1
            last = t
        if not counts:
            raise ValueError("empty inputs")
        if digest(a) != candle_sha or digest(b) != calendar_sha:
            raise ValueError("input changed during audit")
    return dict(status="matches_supplied_calendar", source=source, start=start, endExclusive=end,
                candleSha256=candle_sha, calendarSha256=calendar_sha, bars=sum(counts.values()),
                barsByUTCYear=dict(counts), lastOpenTime=last,
                independentCalendarVerified=False, rightsVerified=False,
                fullHistoryAccepted=False, productNetValidated=False,
                liveRuleChanged=False, automaticOrder=False)


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("candles")
    p.add_argument("calendar")
    p.add_argument("--candle-sha", required=True)
    p.add_argument("--calendar-sha", required=True)
    p.add_argument("--source", required=True)
    p.add_argument("--start", required=True, type=int)
    p.add_argument("--end", required=True, type=int)
    print(json.dumps(audit(**vars(p.parse_args())), sort_keys=True, allow_nan=False))


if __name__ == "__main__":
    main()
