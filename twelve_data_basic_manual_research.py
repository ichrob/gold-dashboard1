"""One-shot Twelve Data Basic research; never part of Bob's live or scheduled paths.

Written permission: occasional manual internal non-display evaluation only.
No dashboard, simulation scheduler, signal, push, DEGIRO or trade integration.
"""
import argparse
import hashlib
import json
import math
import os
import sqlite3
import stat
from datetime import datetime, timedelta, timezone
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import HTTPRedirectHandler, Request, build_opener

BASE = "https://api.twelvedata.com"
SYMBOLS = ("XAU/USD", "EUR/CHF", "CHF/EUR", "EUR/USD", "USD/CHF")
INTERVAL_DAYS = {
    "1min": 1, "5min": 3, "15min": 7, "30min": 14,
    "1h": 30, "4h": 31, "8h": 31, "1day": 31,
}
# Reserve two credits for each one-shot, even though these endpoints normally
# charge one. Small *local* budget leaves significant headroom on Basic.
RESERVED_CREDITS = 2
MINUTE_BUDGET = 4
DAY_BUDGET = 12
MAX_RESPONSE = 256 * 1024
SCHEMA = """
CREATE TABLE IF NOT EXISTS twelve_requests (
  at_utc INTEGER NOT NULL, credits_reserved INTEGER NOT NULL,
  kind TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS twelve_research_originals (
  digest TEXT PRIMARY KEY, at_utc INTEGER NOT NULL,
  kind TEXT NOT NULL, symbol TEXT NOT NULL, interval TEXT NOT NULL,
  start_date TEXT, end_date TEXT, response_json TEXT NOT NULL,
  source TEXT NOT NULL, non_display INTEGER NOT NULL CHECK(non_display=1)
);
"""


class ProviderPayload(dict):
    """Validated transport metadata stays separate from original provider JSON."""

    def __init__(self, payload, credits):
        super().__init__(payload)
        self.credits_observed = credits


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


def _day(value):
    if type(value) is not str or len(value) != 10:
        raise ValueError("Expected YYYY-MM-DD")
    day = datetime.strptime(value, "%Y-%m-%d")
    if day.strftime("%Y-%m-%d") != value:
        raise ValueError("Invalid day")
    return day


def _date(value, daily):
    if daily:
        return _day(value)
    if type(value) is not str or len(value) != 19 or value[10] not in ("T", " "):
        raise ValueError("Expected UTC YYYY-MM-DDTHH:MM:SS or provider space separator")
    # Twelve Data accepts 'T' in request dates, but returns a space in values[].datetime.
    # Normalize solely for parsing; archive the untouched provider payload.
    normalized = value[:10] + "T" + value[11:]
    moment = datetime.strptime(normalized, "%Y-%m-%dT%H:%M:%S")
    if moment.strftime("%Y-%m-%dT%H:%M:%S") != normalized:
        raise ValueError("Invalid datetime")
    return moment


def build_url(kind, symbol, interval, start=None, end=None, now=None):
    if kind not in ("bars", "earliest") or symbol not in SYMBOLS or interval not in INTERVAL_DAYS:
        raise ValueError("Unapproved scope")
    now = now or datetime.now(timezone.utc)
    if now.tzinfo is None:
        raise ValueError("Timezone required")
    params = {"symbol": symbol, "interval": interval}
    if kind == "bars":
        daily = interval == "1day"
        a, b = _date(start, daily), _date(end, daily)
        if not a < b or b - a > timedelta(days=INTERVAL_DAYS[interval]):
            raise ValueError("Window too large or reversed")
        # Historical only: even the requested upper bound must be well closed.
        # Sydney calendar dates are kept as Sydney dates for daily candles.
        if b > now.astimezone(timezone.utc).replace(tzinfo=None) - timedelta(days=2):
            raise ValueError("No current or incomplete history")
        params.update({"start_date": start, "end_date": end})
        if not daily:
            params["timezone"] = "UTC"
    elif start is not None or end is not None:
        raise ValueError("Earliest probe takes no window")
    return BASE + ("/time_series?" if kind == "bars" else "/earliest_timestamp?") + urlencode(params)


def _number(value):
    if isinstance(value, bool) or not isinstance(value, (str, int, float)):
        raise ValueError("Invalid price")
    if isinstance(value, str) and (not value or len(value) > 48):
        raise ValueError("Invalid price")
    try:
        n = float(value)
    except (ValueError, OverflowError):
        raise ValueError("Invalid price") from None
    if not math.isfinite(n) or n <= 0:
        raise ValueError("Invalid price")
    return n


def validate(kind, payload, symbol, interval, start=None, end=None):
    if not isinstance(payload, dict) or payload.get("status") == "error":
        raise ValueError("Provider rejected request")
    if kind == "earliest":
        # Check both documented fields, rather than accepting arbitrary strings
        # as proof of history availability. Keep Sydney daily dates as given.
        timestamp = payload.get("datetime")
        _date(timestamp, interval == "1day")
        unix_time = payload.get("unix_time")
        if type(unix_time) is not int or not 0 < unix_time < 4102444800:
            raise ValueError("Unrecognized earliest unix_time")
        return 1
    if not isinstance(payload.get("meta"), dict) or not isinstance(payload.get("values"), list):
        raise ValueError("Missing OHLC schema")
    if payload["meta"].get("symbol") != symbol or payload["meta"].get("interval") != interval:
        raise ValueError("Wrong symbol or interval")
    values = payload["values"]
    if not 0 < len(values) <= 5000:
        raise ValueError("No bounded history")
    daily = interval == "1day"
    last = None
    for bar in values:
        if not isinstance(bar, dict):
            raise ValueError("Invalid candle")
        t = _date(bar.get("datetime"), daily)
        if not _date(start, daily) <= t < _date(end, daily):
            raise ValueError("Candle outside requested window")
        if last is not None and t >= last:
            raise ValueError("Non-descending/duplicate candles")
        last = t
        o, h, l, c = (_number(bar.get(k)) for k in ("open", "high", "low", "close"))
        if not l <= min(o, c) <= max(o, c) <= h:
            raise ValueError("Invalid OHLC bounds")
    return len(values)


def private_database(filename):
    path = Path(filename).expanduser()
    if not path.is_absolute() or str(path).startswith(("/tmp/", "/var/tmp/", "/mnt/data/", "/workspace/")):
        raise ValueError("Persistent private archive required")
    if not path.parent.is_dir() or path.is_symlink():
        raise ValueError("Invalid archive path")
    if not path.exists():
        fd = os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
        os.close(fd)
    info = path.stat()
    if not stat.S_ISREG(info.st_mode) or info.st_mode & 0o077:
        raise ValueError("Archive must have mode 0600")
    db = sqlite3.connect(path, timeout=8)
    db.executescript(SCHEMA)
    return db


def shared_credit_totals(db, minute_ms, day_ms):
    """Count both generations of reservations inside the caller's write transaction."""
    db.execute("""CREATE TABLE IF NOT EXISTS twelve_requests (
        at_utc INTEGER NOT NULL, credits_reserved INTEGER NOT NULL, kind TEXT NOT NULL)""")
    db.execute("""CREATE TABLE IF NOT EXISTS td_credit_ledger (
        id INTEGER PRIMARY KEY, at_ms INTEGER NOT NULL)""")
    return db.execute("""
        SELECT COALESCE(SUM(CASE WHEN at_ms > ? THEN weight ELSE 0 END), 0),
               COALESCE(SUM(CASE WHEN at_ms >= ? THEN weight ELSE 0 END), 0)
        FROM (
            SELECT at_utc * 1000 AS at_ms, credits_reserved AS weight
            FROM twelve_requests WHERE at_utc >= ?
            UNION ALL
            SELECT at_ms, 1 FROM td_credit_ledger WHERE at_ms >= ?
        )
    """, (minute_ms, day_ms, min(minute_ms, day_ms) // 1000,
          min(minute_ms, day_ms))).fetchone()


def reserve(db, kind, now):
    # SQLite transaction locks only processes sharing this one durable DB;
    # the owner must confirm no other consumer uses the Twelve Data account.
    db.execute("BEGIN IMMEDIATE")
    try:
        minute, day = shared_credit_totals(db, (now - 60) * 1000, (now - now % 86400) * 1000)
        if minute + RESERVED_CREDITS > MINUTE_BUDGET or day + RESERVED_CREDITS > DAY_BUDGET:
            db.rollback()
            return False
        db.execute("INSERT INTO twelve_requests VALUES(?,?,?)", (now, RESERVED_CREDITS, kind))
        db.commit()
        return True
    except Exception:
        db.rollback()
        raise


def request_json(url, api_key):
    if not url.startswith((BASE + "/time_series?", BASE + "/earliest_timestamp?")):
        raise ValueError("Endpoint not allowed")
    if not isinstance(api_key, str) or not 4 <= len(api_key) <= 512:
        raise ValueError("Missing API credential")
    request = Request(url, headers={
        "Authorization": "apikey " + api_key,
        "Accept": "application/json",
        "User-Agent": "BobBasicManualResearch/1",
    })
    try:
        with build_opener(NoRedirect()).open(request, timeout=8) as response:
            data = response.read(MAX_RESPONSE + 1)
            weight = response.headers.get("Api-Credits-Request")
    except (HTTPError, URLError, TimeoutError, OSError, ValueError):
        raise ValueError("Provider unavailable") from None
    if len(data) > MAX_RESPONSE:
        raise ValueError("Response too large")
    # Unexpected cost fails closed, and the reservation remains consumed.
    observed = None
    if weight is not None:
        try:
            observed = int(weight)
            if not 0 < observed <= RESERVED_CREDITS:
                raise ValueError("Unexpected API credit cost")
        except (ValueError, TypeError):
            raise ValueError("Unexpected API credit cost") from None
    try:
        payload = json.loads(data)
        if not isinstance(payload, dict):
            raise ValueError("Expected provider object")
        return ProviderPayload(payload, observed)
    except (ValueError, UnicodeError):
        raise ValueError("Invalid provider response") from None


def run(db, kind, symbol, interval, start=None, end=None, *, env=None,
        now=None, requester=request_json):
    env = os.environ if env is None else env
    if env.get("BOB_TWELVE_BASIC_MANUAL_ENABLED") != "1":
        return {"status": "disabled"}
    if env.get("BOB_TWELVE_ACCOUNT_EXCLUSIVE") != "1":
        return {"status": "account-use-unconfirmed"}
    key = env.get("TWELVE_DATA_API_KEY")
    if not key:
        return {"status": "api-key-not-configured"}
    now = now or datetime.now(timezone.utc)
    url = build_url(kind, symbol, interval, start, end, now)
    stamp = int(now.timestamp())
    if not reserve(db, kind, stamp):
        return {"status": "local-credit-budget-exhausted"}
    try:
        payload = requester(url, key)
        count = validate(kind, payload, symbol, interval, start, end)
        raw = json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=True)
        digest = hashlib.sha256((kind + symbol + interval + str(start) + str(end) + raw).encode()).hexdigest()
        with db:
            db.execute("""INSERT OR IGNORE INTO twelve_research_originals
              VALUES(?,?,?,?,?,?,?,?,?,1)""",
              (digest, stamp, kind, symbol, interval, start, end, raw,
               "Twelve Data Basic manual non-display research"))
        observed = payload.credits_observed if isinstance(payload, ProviderPayload) else None
        return {"status": "stored-research-only", "rows": count,
                "digestPrefix": digest[:10], "usableAsLiveBar": False,
                "usableForTrading": False,
                "reservedCredits": RESERVED_CREDITS,
                "providerCreditsObserved": observed,
                "creditEvidence": "header-observed" if observed is not None else "not-observed"}
    except (ValueError, TypeError, KeyError, sqlite3.Error):
        return {"status": "provider-or-validation-failed"}


def main():
    parser = argparse.ArgumentParser(description="One-off Basic research only; NOT a Bob live data source")
    parser.add_argument("--kind", required=True, choices=("bars", "earliest"))
    parser.add_argument("--symbol", required=True, choices=SYMBOLS)
    parser.add_argument("--interval", required=True, choices=tuple(INTERVAL_DAYS))
    parser.add_argument("--start")
    parser.add_argument("--end")
    parser.add_argument("--archive", required=True)
    args = parser.parse_args()
    try:
        configured = os.environ.get("BOB_TWELVE_RESEARCH_ARCHIVE")
        if not configured or os.path.abspath(args.archive) != configured:
            raise ValueError("Shared research archive required")
        db = private_database(args.archive)
        try:
            result = run(db, args.kind, args.symbol, args.interval, args.start, args.end)
        finally:
            db.close()
        print(json.dumps(result, sort_keys=True))
    except (ValueError, OSError, sqlite3.Error):
        print('{"status":"invalid-or-unready"}')


if __name__ == "__main__":
    main()
