"""Fixed-anchor Wilder DMI research checkpoint; never a live indicator override.

This reproduces an uninterrupted fixed-anchor calculation, NOT a rolling-window
reseed such as Bob's normal DMI. It cannot bridge an unknown missing hour.
"""
from dataclasses import dataclass
from math import isfinite
from offline_candle_recovery import HOUR, original_hourly_archive

VERSION = "fixed-anchor-wilder-dmi-v1"


@dataclass(frozen=True)
class DmiCheckpoint:
    period: int
    source: str
    quote_side: str
    anchor_ms: int
    last_ms: int
    previous_high: float
    previous_low: float
    previous_close: float
    tr: float
    plus: float
    minus: float
    adx: float
    original_archive_refs: tuple


def _movements(h, l, c, b):
    up, down = b["high"] - h, l - b["low"]
    return (max(b["high"] - b["low"], abs(b["high"] - c),
                abs(b["low"] - c)),
            up if up > down and up > 0 else 0,
            down if down > up and down > 0 else 0)


def _dx(t, u, d):
    return 100 * abs(u - d) / (u + d) if t > 0 and u + d > 0 else 0


def _step(t, u, d, moves, p):
    return tuple(v - v / p + m for v, m in zip((t, u, d), moves))


def _checkpoint(b, p, evidence, anchor, t, u, d, adx, refs):
    if not all(isfinite(x) for x in (t, u, d, adx)):
        raise ValueError("nonfinite DMI state")
    return DmiCheckpoint(p, evidence["source"], evidence["quoteSide"],
                         anchor, b["openTime"], b["high"], b["low"],
                         b["close"], t, u, d, adx, refs)


def seed_dmi(bars, evidence, *, now_ms, period=14):
    rows = original_hourly_archive(bars, evidence, now_ms=now_ms)["bars"]
    if type(period) is not int or period < 1 or len(rows) < 2 * period:
        raise ValueError("insufficient fixed-anchor warm-up")
    moves = [_movements(a["high"], a["low"], a["close"], b)
             for a, b in zip(rows, rows[1:])]
    t, u, d = (sum(m[i] for m in moves[:period]) for i in range(3))
    dx = [_dx(t, u, d)]
    for m in moves[period:]:
        t, u, d = _step(t, u, d, m, period)
        dx.append(_dx(t, u, d))
    adx = sum(dx[:period]) / period
    for value in dx[period:]:
        adx = (adx * (period - 1) + value) / period
    return _checkpoint(rows[-1], period, evidence, rows[0]["openTime"],
                       t, u, d, adx, (evidence["archiveRef"],))


def resume_dmi(checkpoint, bars, evidence, *, now_ms):
    """Continue a previously computed, independently trusted checkpoint.
    
    No serialization or checkpoint loader here. Caller must retain evidence and
    establish authenticity before using a stored state. No session-gap bypass.
    """
    rows = original_hourly_archive(bars, evidence, now_ms=now_ms)["bars"]
    q = checkpoint
    if (not isinstance(q, DmiCheckpoint)
            or q.source != evidence["source"]
            or q.quote_side != evidence["quoteSide"]
            or rows[0]["openTime"] != q.last_ms + HOUR
            or type(q.period) is not int or q.period < 1
            or not all(isfinite(v) and v >= 0 for v in
                       (q.tr, q.plus, q.minus, q.adx))
            or not 0 <= q.adx <= 100
            or type(q.anchor_ms) is not int or type(q.last_ms) is not int
            or q.anchor_ms <= 0 or q.anchor_ms % HOUR or q.last_ms % HOUR
            or q.last_ms - q.anchor_ms < (2 * q.period - 1) * HOUR
            or not isinstance(q.original_archive_refs, tuple)
            or not q.original_archive_refs
            or any(not isinstance(ref, str) or not ref.strip()
                   for ref in q.original_archive_refs)
            or not all(type(v) in (int, float) and isfinite(v) and v > 0
                       for v in (q.previous_low, q.previous_high, q.previous_close))
            or not q.previous_low <= q.previous_close <= q.previous_high
            or q.plus + q.minus > q.tr + max(1e-12, q.tr * 1e-12)):
        raise ValueError("invalid checkpoint or missing intervening original hour")
    p = q.period
    h, l, c = q.previous_high, q.previous_low, q.previous_close
    t, u, d, adx = q.tr, q.plus, q.minus, q.adx
    for b in rows:
        t, u, d = _step(t, u, d, _movements(h, l, c, b), p)
        adx = (adx * (p - 1) + _dx(t, u, d)) / p
        h, l, c = b["high"], b["low"], b["close"]
    return _checkpoint(rows[-1], p, evidence, q.anchor_ms, t, u, d, adx,
                       q.original_archive_refs + (evidence["archiveRef"],))


def research_result(q, *, calculated_at):
    return {"version": VERSION, "researchOnly": True, "tradeApproved": False,
            "kind": "fixed-anchor-derived", "source": q.source,
            "anchorAt": q.anchor_ms, "lastOriginalBarAt": q.last_ms,
            "calculatedAt": calculated_at, "archiveRefs": q.original_archive_refs,
            "plusDI": 100 * q.plus / q.tr if q.tr else 0,
            "minusDI": 100 * q.minus / q.tr if q.tr else 0, "adx": q.adx}
