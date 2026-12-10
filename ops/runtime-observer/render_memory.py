"""Summarise existing Render memory samples offline. No API calls or mutations."""
import argparse
from collections import defaultdict
from datetime import datetime, timezone
import json
import math
from statistics import median
import sys

METRICS = ("memory_usage", "memory_limit")


def minute(value):
    if not isinstance(value, str):
        raise ValueError("timestamp must be ISO 8601 with timezone")
    dt = datetime.fromisoformat(value.replace("Z", "+00:00"))
    if dt.utcoffset() is None or dt.second or dt.microsecond:
        raise ValueError("timestamp must identify an exact minute")
    return int(dt.timestamp())


def iso(t):
    return datetime.fromtimestamp(t, timezone.utc).isoformat().replace("+00:00", "Z")


def summarize(payload, resource, start, end):
    lo, hi = minute(start), minute(end)
    if not 0 < hi - lo <= 7 * 86400:
        raise ValueError("use a non-empty window of at most seven days")
    if not resource or payload.get("resourceId") != resource:
        raise ValueError("resource mismatch")
    by_metric = {}
    for metric in payload["metrics"]:
        name = metric["type"]
        if name not in METRICS:
            continue
        if name in by_metric:
            raise ValueError("duplicate metric block")
        points = by_metric[name] = defaultdict(list)
        for series_id, series in enumerate(metric["data"]):
            labels = [(l["field"], l["value"]) for l in series["labels"]]
            if series["unit"] != "bytes" or labels != [("resource", resource)]:
                raise ValueError("expected resource-level bytes for requested resource")
            for item in series["values"]:
                t = minute(item["timestamp"])
                if not lo <= t < hi:
                    continue
                v = item["value"]
                if type(v) not in (float, int) or not math.isfinite(v) or v < 0 or (name == "memory_limit" and v == 0):
                    raise ValueError("invalid memory sample")
                points[t].append((series_id, v))
    if set(by_metric) != set(METRICS):
        raise ValueError("both memory metrics required")
    segments, missing, ambiguous = [], [], []
    last_key = None
    for t in range(lo, hi, 60):
        used, limit = (by_metric[name].get(t, ()) for name in METRICS)
        if len(used) > 1 or len(limit) > 1:
            ambiguous.append(iso(t))
        elif not used or not limit:
            missing.append(iso(t))
        else:
            (us, value), (ls, cap) = used[0], limit[0]
            key = (us, ls, cap)
            if key != last_key:
                segments.append([])
            segments[-1].append((t, 100 * value / cap))
            last_key = key
            continue
        last_key = None

    def stats(rows):
        vals = [v for _, v in rows]
        longest = current = 0
        for v in vals:
            current = current + 1 if v >= 80 else 0
            longest = max(longest, current)
        band = sum(40 <= v <= 60 for v in vals)
        return dict(first=iso(rows[0][0]), last=iso(rows[-1][0]), minutes=len(vals),
                    median_pct=round(median(vals), 4), peak_pct=round(max(vals), 4),
                    at_or_above_80=sum(v >= 80 for v in vals),
                    longest_at_or_above_80_minutes=longest,
                    in_40_to_60=band, in_40_to_60_pct=round(100 * band / len(vals), 4))

    return dict(resource=resource, start=iso(lo), end_exclusive=iso(hi),
                expected=(hi-lo)//60, paired=sum(map(len, segments)),
                missing=missing, ambiguous=ambiguous, segments=[stats(s) for s in segments])


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for key in ("resource", "start", "end"):
        parser.add_argument(key)
    args = parser.parse_args()
    json.dump(summarize(json.load(sys.stdin), args.resource, args.start, args.end),
              sys.stdout, allow_nan=False)
    print()
