"""One bounded read-only parity check on original closed BiQuote minutes."""
import hashlib
import hmac
import json
import os
import time
from datetime import datetime, timezone
from decimal import Decimal
from urllib.parse import parse_qs, urlsplit

from aiven_health import TARGET_LOCK_SQL, configured
from aiven_research_admission import assess
from aiven_synthetic_scratch_probe import current_sql_health
from candle_reliability import validated

KEY = "biquote/1m"
SIZE = 600
WINDOWS = (5, 15, 60)
SQL = """WITH windows AS (
    SELECT v,
        sum(v) OVER (ORDER BY n ROWS BETWEEN 4 PRECEDING AND CURRENT ROW) AS w5,
        sum(v) OVER (ORDER BY n ROWS BETWEEN 14 PRECEDING AND CURRENT ROW) AS w15,
        sum(v) OVER (ORDER BY n ROWS BETWEEN 59 PRECEDING AND CURRENT ROW) AS w60
    FROM unnest(%s::numeric[]) WITH ORDINALITY AS prices(v,n)
) SELECT count(*), sum(v), sum(w5), sum(w15), sum(w60) FROM windows"""


def latest_window(rows):
    bars = validated(KEY, rows)
    length = 0
    end = None
    previous = None
    for i, bar in enumerate(bars):
        clock = bar["openTime"]
        length = length + 1 if previous == clock - 60000 else 1
        if length >= SIZE:
            end = i + 1
        previous = clock
    return bars[end-SIZE:end] if end is not None else []


def reference(prices):
    prefix = [Decimal(0)]
    for price in prices:
        prefix.append(prefix[-1] + price)
    return (len(prices), prefix[-1], *(
        sum(prefix[i] - prefix[max(0, i-width)] for i in range(1, len(prefix)))
        for width in WINDOWS))


def external_window(snapshot):
    """Verify the committed D1 window before selecting contiguous original minutes."""
    head, rows = snapshot['head'], snapshot['rows']
    if (not isinstance(rows, list) or not 1 <= len(rows) <= 2000 or
            head['row_count'] != len(rows) or type(head['revision']) is not int or head['revision'] < 1):
        raise ValueError('Invalid external candle window')
    digest = hashlib.sha256(('[' + ','.join(rows) + ']').encode('utf-8')).hexdigest()
    if not hmac.compare_digest(digest, head['digest']):
        raise ValueError('External candle checksum mismatch')
    parsed = [json.loads(row) for row in rows]
    if parsed[-1]['openTime'] != head['latest']:
        raise ValueError('External candle clock mismatch')
    return latest_window(parsed)


def run(env):
    from psycopg import connect
    from cloudflare_candle_publish import exchange
    started = time.monotonic()
    evidence = json.loads(env["BOB_AIVEN_CANDLE_PILOT"])
    host, archive = evidence["host"], evidence["archive"]
    budget = 256 * 1024
    if not configured(env):
        return {"status": "target-unavailable"}
    if assess(host, None, archive, requested_bytes=budget, ram_max_pct=75.0)["reasons"] != ["aiven-sql-freshness-unverified"]:
        return {"status": "capacity-or-recovery-unverified"}
    options = "-c default_transaction_read_only=on -c statement_timeout=1500 -c lock_timeout=250"
    uri = env["BOB_ARCHIVE_RESTORE_DATABASE_URL"]
    ca = parse_qs(urlsplit(uri).query).get("sslrootcert", [None])[0] or env.get("BOB_AIVEN_TEST_CA_FILE") or "/etc/secrets/bob_aiven_ca.pem"
    token = env.get('BOB_CANDLE_REPLAY_READ_TOKEN')
    if not token:
        return {"status": "external-source-unconfigured"}
    snapshot = exchange(KEY, token, 'GET')
    bars = external_window(snapshot)
    if not bars:
        return {"status": "insufficient-contiguous-minutes"}
    with connect(uri, sslmode="verify-full", sslrootcert=ca, connect_timeout=5,
                 options=options, autocommit=True, application_name="bob_candle_parity") as target:
        if target.execute(TARGET_LOCK_SQL).fetchone() != (True,):
            return {"status": "restore-busy"}
        def check():
            return assess(host, current_sql_health(target), archive, requested_bytes=budget, ram_max_pct=75.0)["reasons"]
        reasons = check()
        if reasons:
            return {"status": "blocked", "reasons": reasons}
        prices = [Decimal(str(bar["close"])) for bar in bars]
        reasons = check()
        if reasons:
            return {"status": "blocked", "reasons": reasons}
        sql_start = time.monotonic()
        actual = target.execute(SQL, (prices,)).fetchone()
        sql_ms = round(1000 * (time.monotonic() - sql_start))
        return {"status": "matched" if actual == reference(prices) else "mismatch",
                "rows": len(prices), "source": KEY, "sourceStore": "cloudflare-d1",
                "sourceRevision": snapshot["head"]["revision"], "firstOpenMs": bars[0]["openTime"],
                "lastOpenMs": bars[-1]["openTime"], "sqlRoundtripMs": sql_ms,
                "endToEndMs": round(1000 * (time.monotonic()-started)),
                "observedAt": datetime.now(timezone.utc).isoformat()}


def report_once():
    if not os.environ.get("BOB_AIVEN_CANDLE_PILOT"):
        return
    try:
        result = run(os.environ)
    except Exception as exc:
        result = {"status": "failed", "errorType": type(exc).__name__}
    print("BOB_AIVEN_CANDLE_PILOT " + json.dumps(result), flush=True)
