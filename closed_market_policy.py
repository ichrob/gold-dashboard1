"""Permanent closed-market resource policy; no inferred holiday closures.

Weekend hours reuse Bob's existing Zurich contract. Holiday intervals must
be supplied from verified venue/source schedules, separately for gold and
products. A generic exchange holiday advisory is never a closure signal.
"""
import json
import os
import time
from datetime import datetime


def _windows(env, scope):
    raw = env.get("BOB_CONFIRMED_MARKET_CLOSURES", "")
    if not isinstance(raw, str) or len(raw) > 16384:
        return []
    try:
        items = json.loads(raw)
    except ValueError:
        return []
    if not isinstance(items, list) or len(items) > 64:
        return []
    result = []
    for item in items:
        if not isinstance(item, dict) or set(item) != {
                "scope", "start", "end", "source", "confirmed"}:
            continue
        if (item["scope"] != scope or item["confirmed"] is not True
                or not isinstance(item["source"], str)
                or not item["source"].startswith("https://")
                or len(item["source"]) > 512):
            continue
        try:
            start = datetime.fromisoformat(item["start"].replace("Z", "+00:00"))
            end = datetime.fromisoformat(item["end"].replace("Z", "+00:00"))
            if start.tzinfo is None or end.tzinfo is None:
                continue
            a, b = start.timestamp(), end.timestamp()
        except (ValueError, TypeError, AttributeError, OverflowError, OSError):
            continue
        if 0 < b-a <= 96*3600:
            result.append((a,b))
    return result


def closed_seconds(scope, now_ms=None, env=None):
    if scope not in ("gold", "products"):
        raise ValueError("Unknown market scope")
    import background_push
    now_ms = int(time.time()*1000) if now_ms is None else now_ms
    now = now_ms/1000
    remaining = background_push.gold_weekend_seconds_remaining(now_ms)
    for start, end in _windows(os.environ if env is None else env, scope):
        if start <= now < end:
            remaining = max(remaining, end-now)
    return remaining


def historical_ticks(start_delay):
    """Yield only while a market is open, including on a fresh service start."""
    time.sleep(start_delay)
    while True:
        now = int(time.time() * 1000)
        remaining = min(closed_seconds("gold", now), closed_seconds("products", now))
        if remaining > 0:
            # Preserve the workers' stagger when they resume at the same opening.
            time.sleep(remaining + start_delay)
            continue
        yield
        time.sleep(900)
