"""Sample Aiven's control plane and keep one private service-status snapshot."""
import json
import os
import re
import sys
from datetime import datetime, timedelta, timezone
from urllib.error import HTTPError, URLError
from urllib.request import Request, build_opener

from history_turso_index import NoRedirect, execute

SERVICE_LIST = "https://api.aiven.io/v1/project/robsimon-eb22/service?include_secrets=false"
SERVICES = {
    "bob-archive-restore": "pg",
    "bob-valkey-cache": "valkey",
    "bob-opensearch": "opensearch",
}
UNKNOWN = "UNKNOWN"
MAX_BYTES = 2 * 1024 * 1024


def service_states(payload):
    rows = payload["services"]
    if not isinstance(rows, list):
        raise ValueError("Invalid service list")
    result = {}
    for row in rows:
        name = row["service_name"]
        if name not in SERVICES:
            continue
        state = row.get("state")
        if name in result or row.get("service_type") != SERVICES[name]:
            result[name] = UNKNOWN
        elif isinstance(state, str) and re.fullmatch(r"[A-Z][A-Z_]{0,31}", state):
            result[name] = state
        else:
            result[name] = UNKNOWN
    return [result.get(name, UNKNOWN) for name in SERVICES]


def sample():
    request = Request(SERVICE_LIST, headers={
        "Authorization": "aivenv1 " + os.environ["BOB_AIVEN_METRICS_TOKEN"],
        "Accept": "application/json",
    })
    with build_opener(NoRedirect()).open(request, timeout=15) as response:
        body = response.read(MAX_BYTES + 1)
        if len(body) > MAX_BYTES:
            raise ValueError("Oversized service list")
        return service_states(json.loads(body))


def current_slot_start(now):
    start = now.replace(minute=23, second=0, microsecond=0)
    return start if start <= now else start - timedelta(hours=1)


def main():
    now = datetime.now(timezone.utc)
    observed_at = now.isoformat()
    execute("""CREATE TABLE IF NOT EXISTS bob_aiven_service_status (
        slot INTEGER PRIMARY KEY CHECK (slot = 1), checked_at TEXT NOT NULL,
        postgresql TEXT NOT NULL, valkey TEXT NOT NULL, opensearch TEXT NOT NULL)""")
    if os.environ.get("GITHUB_EVENT_NAME") in ("schedule", "workflow_run"):
        present = execute("""SELECT 1 FROM bob_aiven_service_status WHERE slot=1
            AND checked_at BETWEEN ? AND ?
            AND postgresql='RUNNING' AND valkey='RUNNING' AND opensearch='RUNNING'""",
            [current_slot_start(now).isoformat(), observed_at], want_rows=True)
        if present:
            print("Verified healthy private snapshot already present for this hourly interval.")
            return
    try:
        states = sample()
    except (HTTPError, URLError, TimeoutError, ValueError, KeyError, TypeError) as exc:
        states = [UNKNOWN] * len(SERVICES)
        reason = f"HTTP {exc.code}" if isinstance(exc, HTTPError) else type(exc).__name__
        print(f"Aiven status read unavailable ({reason})", file=sys.stderr)
    execute("""INSERT INTO bob_aiven_service_status
        (slot, checked_at, postgresql, valkey, opensearch) VALUES (1, ?, ?, ?, ?)
        ON CONFLICT(slot) DO UPDATE SET checked_at=excluded.checked_at,
        postgresql=excluded.postgresql, valkey=excluded.valkey, opensearch=excluded.opensearch
        WHERE excluded.checked_at > bob_aiven_service_status.checked_at""", [observed_at, *states])
    stored = execute("""SELECT 1 FROM bob_aiven_service_status WHERE slot=1
        AND checked_at=? AND postgresql=? AND valkey=? AND opensearch=?""",
        [observed_at, *states], want_rows=True)
    if not stored:
        raise SystemExit("Private snapshot readback failed.")
    if any(state != "RUNNING" for state in states):
        raise SystemExit("Check the private Aiven service-status snapshot.")
    print("Three service checks passed. Private snapshot saved at " + observed_at)


if __name__ == "__main__":
    main()
