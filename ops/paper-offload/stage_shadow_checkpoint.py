"""Copy one complete confirmed-shadow snapshot into the D1 rehearsal slot.

Run once with DATABASE_URL, CLOUDFLARE_ACCOUNT_ID, BOB_D1_CATALOG_ID and
CLOUDFLARE_API_TOKEN supplied by the execution environment. No scheduler.
"""
import hashlib
import json
import math
import os
import re
import sys
import uuid
from decimal import Decimal
from pathlib import Path
from urllib.error import HTTPError
from urllib.request import HTTPRedirectHandler, Request, build_opener

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
import paper_checkpoint

VERSION = "confirmed-scenario-shadow-v1"
SLOT = "rehearsal-confirmed-shadow-v1"
SOURCE = paper_checkpoint.read_sql(paper_checkpoint.SHADOW, as_text=True)
WRITE = """INSERT INTO bob_confirmed_shadow_state_v1
(stream, owner_epoch, revision, checked_at, payload)
VALUES (?, 1, 1, ?, json_remove(?, '$.checkedAt'))
ON CONFLICT(stream) DO UPDATE SET revision = revision + 1,
checked_at = excluded.checked_at, payload = excluded.payload
WHERE owner_epoch = 1 AND excluded.checked_at > checked_at
AND json_type(payload, '$.startedAt') = 'integer'
AND json_type(payload, '$.scenarios') = 'integer'
AND json_type(payload, '$.capacityRejected') = 'integer'
AND json_extract(payload, '$.startedAt') = json_extract(excluded.payload, '$.startedAt')
AND json_extract(payload, '$.scenarios') <= json_extract(excluded.payload, '$.scenarios')
AND json_extract(payload, '$.capacityRejected') <= json_extract(excluded.payload, '$.capacityRejected')"""
READ = """SELECT revision, owner_epoch, checked_at, payload
FROM bob_confirmed_shadow_state_v1 WHERE stream = ?"""


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args):
        return None


def strict_object(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("duplicate checkpoint field")
        result[key] = value
    return result


def invalid_constant(value):
    raise ValueError("non-finite checkpoint value")


def decode_checkpoint(raw):
    return json.loads(raw, parse_float=Decimal, parse_constant=invalid_constant,
                      object_pairs_hook=strict_object)


def validate_interoperable_numbers(value):
    """Fail before staging data that the JS reader cannot represent faithfully."""
    if type(value) is int:
        if abs(value) >= 2**53:
            raise ValueError("unsafe checkpoint integer")
    elif type(value) is Decimal:
        number = float(value)
        if (not math.isfinite(number) or Decimal(str(number)) != value
                or (number.is_integer() and abs(number) >= 2**53)):
            raise ValueError("checkpoint number loses precision in JS reader")
    elif isinstance(value, dict):
        for item in value.values():
            validate_interoperable_numbers(item)
    elif isinstance(value, list):
        for item in value:
            validate_interoperable_numbers(item)


def equal_json(left, right):
    # Python considers True == 1 and False == 0. A verified JSON checkpoint
    # must not silently replace booleans with numbers (or vice versa).
    if type(left) is bool or type(right) is bool:
        return type(left) is type(right) and left == right
    if isinstance(left, dict) and isinstance(right, dict):
        return left.keys() == right.keys() and all(
            equal_json(left[key], right[key]) for key in left)
    if isinstance(left, list) and isinstance(right, list):
        return len(left) == len(right) and all(
            equal_json(a, b) for a, b in zip(left, right))
    if type(left) in (int, Decimal) and type(right) in (int, Decimal):
        return left == right
    return type(left) is type(right) and left == right


def validate(raw):
    if len(raw.encode("utf-8")) > 512 * 1024:
        raise ValueError("checkpoint exceeds transfer limit")
    state = decode_checkpoint(raw)
    if not isinstance(state, dict) or state.get("version") != VERSION or state.get("realOrders") is not False:
        raise ValueError("unexpected checkpoint identity")
    for key, kind in (("checkedAt", int), ("startedAt", int), ("active", list),
                      ("recent", list), ("profiles", dict), ("lastBars", dict),
                      ("scenarios", int), ("capacityRejected", int)):
        if type(state.get(key)) is not kind:
            raise ValueError("incomplete checkpoint: " + key)
    if not 0 < state["startedAt"] <= state["checkedAt"] < 2**53:
        raise ValueError("invalid checkpoint clock")
    for key in ("scenarios", "capacityRejected"):
        if not 0 <= state[key] < 2**53:
            raise ValueError("invalid checkpoint counter: " + key)
    validate_interoperable_numbers(state)
    return state


def stage(raw, query):
    state = validate(raw)
    at = state["checkedAt"]
    query(WRITE, [SLOT, at, raw])
    rows = query(READ, [SLOT])
    if len(rows) != 1 or rows[0]["owner_epoch"] != 1 or rows[0]["checked_at"] != at:
        raise ValueError("snapshot no longer matches rehearsal slot")
    restored = decode_checkpoint(rows[0]["payload"])
    restored["checkedAt"] = rows[0]["checked_at"]
    if not equal_json(restored, state):
        raise ValueError("full checkpoint comparison failed")
    return dict(checkedAt=at, revision=rows[0]["revision"],
                sourceSha256=hashlib.sha256(raw.encode()).hexdigest(),
                fullStateVerified=True, stream=SLOT)


def api_query():
    account = os.environ["CLOUDFLARE_ACCOUNT_ID"]
    if not re.fullmatch(r"[a-f0-9]{32}", account):
        raise ValueError("invalid Cloudflare account ID")
    database = str(uuid.UUID(os.environ["BOB_D1_CATALOG_ID"]))
    token = os.environ["CLOUDFLARE_API_TOKEN"]
    url = f"https://api.cloudflare.com/client/v4/accounts/{account}/d1/database/{database}/query"
    opener = build_opener(NoRedirect())

    def query(sql, params):
        request = Request(url, data=json.dumps(dict(sql=sql, params=params)).encode(),
                          headers={"Authorization": "Bearer " + token, "Content-Type": "application/json"})
        with opener.open(request, timeout=12) as response:
            body = json.load(response)
        if not body.get("success") or not body["result"][0].get("success"):
            raise RuntimeError("D1 query failed")
        return body["result"][0]["results"]
    return query


def main():
    import psycopg
    query = api_query()
    with psycopg.connect(os.environ["DATABASE_URL"], connect_timeout=5,
                         application_name="bob_shadow_staging",
                         options="-c default_transaction_read_only=on -c statement_timeout=3000") as conn:
        row = conn.execute(SOURCE, (VERSION,)).fetchone()
    if row is None:
        raise ValueError("original checkpoint unavailable")
    print(json.dumps(stage(row[0], query)))


if __name__ == "__main__":
    try:
        main()
    except HTTPError as error:
        sys.exit(f"D1 request failed: HTTP {error.code}")
    except Exception as error:
        # Driver errors may include connection details. Never print their raw text.
        sys.exit(f"Staging failed ({type(error).__name__})")
