"""Bounded post-commit comparison with the private paper model via Bob's gateway."""
import json
import os
import queue
import threading
import time
from urllib.error import HTTPError
from urllib.request import Request, build_opener

from paper_offload_entry_pilot import canonical, digest

URL = "https://bob-source-state.robsimon.workers.dev/v1/paper-shadow/compare"
BAR_FIELDS = ("openTime", "open", "high", "low", "close", "source", "instrument",
              "isOpen", "providerIsOpen", "estimated", "originalSourceAt")
SPOT_FIELDS = ("xaus", "spot_price_as_of", "xaus_is_spot", "is_genuine_xauusd_spot", "estimated")
MARKET_FIELDS = ("ready", "priceFresh", "direction", "analysisBarAt", "dataAt", "price")
_pending = queue.Queue(maxsize=2)
_lock = threading.Lock()
_accepted = {}
_thread = None


def enabled():
    # Research comparison is external-only. Old retained opt-in variables
    # must not restart Render work, even with a valid token and future expiry.
    if any(key in os.environ for key in ("RENDER", "RENDER_SERVICE_ID", "RENDER_EXTERNAL_URL")):
        return False
    try:
        return (os.environ.get("BOB_SIMULATION_PAUSED") != "1"
                and int(os.environ.get("BOB_PAPER_SHADOW_COMPARE_UNTIL", "0")) > time.time()
                and bool(os.environ.get("BOB_PAPER_COMPARE_TOKEN")))
    except ValueError:
        return False


def subset(value, fields):
    if not isinstance(value, dict):
        return {}
    return {key: value[key] for key in fields if key in value}


def packet(family, comparison, bundle, market):
    old, state, now, profiles = comparison
    if not old or type(old.get("checkedAt")) is not int or state.get("checkedAt") != now:
        raise ValueError("missing predecessor or declined tick")
    frames = (bundle.get("history") or {}).get("bars_by_tf") or {}
    bars = {}
    frames_needed = ("1m", "5m", "15m") if family == "independent-intraday" else ("1m",)
    for frame in frames_needed:
        rows = frames.get(frame)
        if isinstance(rows, list):
            if frame == "5m":
                # Match original_five_minute_bars' eligible tail, including bad bars
                # so the remote model can reject them for exactly the same reason.
                rows = [row for row in rows if isinstance(row, dict)
                        and type(row.get("openTime")) is int and row["openTime"] + 300000 <= now][-20:]
            bars[frame] = [subset(row, BAR_FIELDS) for row in rows]
    request = dict(protocol="bob-paper-tick-v1", state=old, expectedStateDigest=digest(old),
                   now=now, market=subset(market, MARKET_FIELDS),
                   bundle=dict(spots=subset(bundle.get("spots"), SPOT_FIELDS),
                               history=dict(bars_by_tf=bars)))
    if family == "confirmed-scenario":
        request["profiles"] = profiles
    return family, now, canonical(request), digest(state)


def deliver(item):
    # A queued item can outlive the bounded measurement window or a pause.
    # Process-local acceptance counts are not a durable global request quota.
    if not enabled():
        return "skipped-disabled"
    from bob_auth import NoRedirect
    family, now, raw, expected = item
    req = Request(URL, data=raw, method="POST", headers={
        "Authorization": "Bearer " + os.environ["BOB_PAPER_COMPARE_TOKEN"],
        "Content-Type": "application/json", "User-Agent": "Bob-Paper-Comparison/1.0",
        "X-Bob-Paper-Family": family,
        "X-Bob-Next-Digest": expected})
    opener = build_opener(NoRedirect())
    if not enabled():
        return "skipped-disabled"
    with opener.open(req, timeout=5) as response:
        result = json.loads(response.read(1025))
    if result.get("status") == "replayed":
        return "replayed"
    if (result.get("status") != "matched" or result.get("checkedAt") != now
            or result.get("nextDigest") != expected):
        raise ValueError("unconfirmed comparison")
    return "matched"


def _run():
    while True:
        items = _pending.get()
        try:
            for item in items:
                family, now, _, _ = item
                try:
                    status = deliver(item)
                except Exception as exc:
                    status = "error-" + type(exc).__name__
                    code = getattr(exc, "code", None)
                    if isinstance(code, int):
                        status += "-" + str(code)
                    if isinstance(exc, HTTPError) and exc.code == 403:
                        try:
                            detail = exc.read(512)
                        except OSError:
                            detail = b""
                        if detail == b"paper-auth":
                            status += "-route-token"
                        elif b"1010" in detail:
                            status += "-edge-1010"
                print(f"BOB_PAPER_SHADOW_COMPARE family={family} checkedAt={now} status={status}", flush=True)
        finally:
            _pending.task_done()


def submit(comparisons, bundle, market):
    global _thread
    if not enabled():
        return
    with _lock:
        batch = []
        for family, comparison in comparisons:
            if _accepted.get(family, 0) >= 2:
                continue
            try:
                batch.append(packet(family, comparison, bundle, market))
            except (ValueError, TypeError, OverflowError, RecursionError):
                print(f"BOB_PAPER_SHADOW_COMPARE family={family} status=input-rejected", flush=True)
        if not batch:
            return
        if _thread is None:
            _thread = threading.Thread(target=_run, daemon=True, name="paper-shadow-compare")
            _thread.start()
        try:
            _pending.put_nowait(batch)
        except queue.Full:
            print("BOB_PAPER_SHADOW_COMPARE status=queue-full", flush=True)
            return
        for family, *_ in batch:
            _accepted[family] = _accepted.get(family, 0) + 1
