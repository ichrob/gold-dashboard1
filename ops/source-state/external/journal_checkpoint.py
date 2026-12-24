"""Manual Turso staging checkpoint from the independently verified #2314 receipt."""
import base64
from contextlib import closing
from datetime import datetime, timezone
import gzip
import hashlib
import io
import json
import math
import os
from pathlib import Path
import sys
from urllib.request import Request, build_opener

from b2_archive_admission import list_first_page_versions
from verify_archive import verify_download

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT))
from external_history_batch import BUCKET, b2_client
from history_turso_index import URL, NoRedirect, execute

# Release receipt: #2314 / 7383769314, including the separate landing comparison.
SQL_SHA = "5560c625c02a37d7fd9ed735c12f7dec625fc7a41b9902b6e3835e827a4dde62"
SQL_BYTES = 5_080_247
GZIP_SHA = "9235e6587c29ddced54356afe1668953179fef87eb32d741fd7d38229b887f7e"
GZIP_BYTES = 699_984
KEY = f"bob/operations/{SQL_SHA}.sql.gz"
# Column and primary-key order from the original typed restore.
TABLES = (
    ("operations_v1", "id stage observed received event", "id", 6637),
    ("operation_codes_v1", "code observed event_id good bad", "code,observed,event_id", 0),
    ("health_flags_v2", "code flags good bad", "code,flags", 79),
    ("health_samples_v2", "flags observed event_id", "flags,observed,event_id", 3444),
    ("repairs_v1", "id kind code at received", "id", 124),
    ("status_views_v1", "name key at payload", "name,key", 0),
)
TIME_COLUMNS = {"observed", "received", "at"}
MAX_REPLY = 12 * 1024 * 1024
MAX_RESERVE_AGE_SECONDS = 600


def scope_status(storage):
    """Only bounded booleans about the single configured archive target."""
    allowed = storage["allowed"]
    buckets = allowed["buckets"]
    prefix = allowed["namePrefix"]
    capabilities = allowed["capabilities"]
    bucket_allowed = buckets is None or (
        isinstance(buckets, list) and any(b.get("name") == BUCKET for b in buckets))
    return {"regionMatches": storage["s3ApiUrl"] == "https://s3.eu-central-003.backblazeb2.com",
            "bucketAllowed": bucket_allowed,
            "prefixAllowed": prefix is None or (isinstance(prefix,str) and KEY.startswith(prefix)),
            "listFiles": "listFiles" in capabilities, "readFiles": "readFiles" in capabilities,
            "writeFiles": "writeFiles" in capabilities}


def native_authorization():
    # Backblaze's fixed HTTPS native authorization endpoint. No redirect or
    # logging of provider responses or tokens. Native metadata uses a pinned origin.
    basic = base64.b64encode((os.environ["B2_KEY_ID"]+":"+
                              os.environ["B2_APPLICATION_KEY"]).encode()).decode("ascii")
    request = Request("https://api.backblazeb2.com/b2api/v4/b2_authorize_account",
                      headers={"Authorization": "Basic "+basic, "Accept":"application/json"})
    with build_opener(NoRedirect()).open(request, timeout=12) as response:
        raw = response.read(65537)
    if len(raw) > 65536:
        raise ValueError("Oversized B2 authorization metadata")
    return json.loads(raw)


def inspect_access():
    return scope_status(native_authorization()["apiInfo"]["storageApi"])


def verify_native_private_bucket(check_reserve):
    # Scope the metadata query to the fixed B2 bucket. Never forward the native
    # token to a URL supplied by a response or follow a redirect.
    check_reserve()
    auth = native_authorization()
    storage = auth["apiInfo"]["storageApi"]
    endpoint = "https://api003.backblazeb2.com"
    if storage["apiUrl"] != endpoint or not scope_status(storage)["regionMatches"]:
        raise ValueError("Unexpected B2 metadata region")
    bucket_id = "f7c2075657f02adaa42e0a1e"
    request = Request(endpoint + "/b2api/v4/b2_list_buckets",
                      data=json.dumps({"accountId": auth["accountId"], "bucketId": bucket_id}).encode(),
                      headers={"Authorization": auth["authorizationToken"], "Content-Type": "application/json"})
    check_reserve()
    with build_opener(NoRedirect()).open(request, timeout=12) as response:
        raw = response.read(65537)
    if len(raw) > 65536:
        raise ValueError("Oversized B2 metadata")
    buckets = json.loads(raw)["buckets"]
    if len(buckets) != 1 or (buckets[0]["bucketId"], buckets[0]["bucketName"], buckets[0]["bucketType"]) != (
            bucket_id, BUCKET, "allPrivate"):
        raise ValueError("Private journal bucket unconfirmed")


def free_reserve(proof, now):
    """Account-level free bytes observed within ten minutes, on the same UTC day."""
    try:
        stamp, storage, download = proof.split(",")
        at = datetime.fromisoformat(stamp.replace("Z", "+00:00"))
        if at.tzinfo is None or not storage.isascii() or not storage.isdecimal() or not download.isascii() or not download.isdecimal():
            raise ValueError
        at = at.astimezone(timezone.utc)
        if (at > now or at.date() != now.date()
                or (now - at).total_seconds() > MAX_RESERVE_AGE_SECONDS
                or int(download) < GZIP_BYTES):
            raise ValueError
        return int(storage)
    except (AttributeError, ValueError, OverflowError):
        raise ValueError("Current provider download/storage reserve evidence required") from None


def row_query():
    # One read statement and one snapshot for the six tables, with bounded
    # response and expected counts. Any content change fails the anchored SHA.
    parts = []
    for table, columns, order, count in TABLES:
        fields = ",".join(f"printf('%!.26g',{col})" if col in TIME_COLUMNS else col
                          for col in columns.split())
        parts.append(f"""SELECT '{table}' AS tbl, n, line FROM
            (SELECT row_number() OVER(ORDER BY {order}) AS n, json_array({fields}) AS line
             FROM bob_next_{table} ORDER BY {order} LIMIT {count + 1})""")
    return " UNION ALL ".join(parts) + " ORDER BY tbl,n"


def read_turso():
    body = {"requests": [{"type": "execute", "stmt": {"sql": row_query(), "want_rows": True}},
                         {"type": "close"}]}
    request = Request(URL, data=json.dumps(body).encode(), headers={
        "Authorization": "Bearer " + os.environ["TURSO_AUTH_TOKEN"],
        "Content-Type": "application/json"})
    with build_opener(NoRedirect()).open(request, timeout=45) as response:
        raw = response.read(MAX_REPLY + 1)
    if len(raw) > MAX_REPLY:
        raise ValueError("Turso response exceeds checkpoint size limit")
    result = json.loads(raw)["results"][0]
    if result["type"] != "ok":
        raise ValueError("Turso snapshot read failed")
    result = result["response"]["result"]
    if [col["name"] for col in result["cols"]] != ["tbl", "n", "line"]:
        raise ValueError("Turso result schema mismatch")
    for t, n, line in result["rows"]:
        if (t["type"], n["type"], line["type"]) != ("text", "integer", "text"):
            raise ValueError("Unexpected libSQL value types")
        yield t["value"], int(n["value"]), json.loads(line["value"])


def literal(column, value):
    if column in TIME_COLUMNS:
        number = float(value)
        if not math.isfinite(number):
            raise ValueError("Invalid time")
        return repr(number)
    if type(value) is int:
        return str(value)
    if type(value) is not str:
        raise ValueError("Unsupported journal value type")
    if "\x00" in value:
        return "CAST(X'" + value.encode().hex() + "' AS TEXT)"
    return "'" + value.replace("'", "''") + "'"


def build(rows):
    grouped = {name: [] for name, *_ in TABLES}
    for table, number, values in rows:
        if table not in grouped or number != len(grouped[table]) + 1:
            raise ValueError("Unexpected staging row or order")
        grouped[table].append(values)
    schema_dir = Path(__file__).resolve().parents[1]
    schema = "\n".join((schema_dir / (name + "-schema.sql")).read_text()
                       for name in ("operations", "ledger", "status"))
    parts = [schema, "\nBEGIN;\n"]
    for table, fields, _, count in TABLES:
        if len(grouped[table]) != count:
            raise ValueError("Staging row count differs from the independent receipt")
        columns = fields.split()
        for row in grouped[table]:
            encoded = ",".join(literal(c, v) for c, v in zip(columns, row, strict=True))
            parts.append(f"INSERT INTO bob_{table}({','.join(columns)}) VALUES ({encoded});\n")
    parts.append("COMMIT;\n")
    sql = "".join(parts).encode()
    if len(sql) != SQL_BYTES or hashlib.sha256(sql).hexdigest() != SQL_SHA:
        raise ValueError("SQL differs from the independent Turso source receipt")
    packed = gzip.compress(sql, compresslevel=6, mtime=0)
    if len(packed) != GZIP_BYTES or hashlib.sha256(packed).hexdigest() != GZIP_SHA:
        raise ValueError("Compressed checkpoint differs from the independent receipt")
    return packed


def journal_client():
    # This checkpoint is below one MB and already fully buffered. B2's S3
    # endpoint can close a streaming PUT during its HTTP 100-continue handshake.
    # On an ambiguous response, the next run must inspect versions before PUT.
    os.environ["AWS_MAX_ATTEMPTS"] = "1"
    os.environ["AWS_REQUEST_CHECKSUM_CALCULATION"] = "when_required"
    client = b2_client()

    def fixed_body(request, **kwargs):
        if "Expect" in request.headers:
            del request.headers["Expect"]

    client.meta.events.register_last("before-sign.s3.PutObject", fixed_body)
    return client


def reserve_upload():
    # The regional S3 endpoint rejects conditional PUT. This durable unique row
    # gives one runner one attempt, even after runner death or a lost response.
    # Existing remote versions are restored without consulting this table.
    execute("""CREATE TABLE IF NOT EXISTS bob_b2_journal_upload_claim_v1 (
        object_key TEXT PRIMARY KEY NOT NULL, gzip_sha256 TEXT NOT NULL
    )""")
    execute("INSERT INTO bob_b2_journal_upload_claim_v1(object_key,gzip_sha256) VALUES (?,?)",
            (KEY, GZIP_SHA))


def assert_no_remote_version(client):
    if list_first_page_versions(client, BUCKET, KEY):
        raise ValueError("Prior B2 version or hide marker requires owner review")


def archive(client, reader, storage, *, allow_new, recheck_reserve=None):
    location = dict(Bucket=BUCKET, Key=KEY)

    def check_reserve():
        return storage if recheck_reserve is None else recheck_reserve()

    check_reserve()
    try:
        acl = client.get_bucket_acl(Bucket=BUCKET)
    except client.exceptions.ClientError as exc:
        if (exc.response["ResponseMetadata"]["HTTPStatusCode"] != 403
                or exc.response["Error"]["Code"] != "AccessDenied"):
            raise
        verify_native_private_bucket(check_reserve)
    else:
        owner = acl["Owner"]["ID"]
        if not owner or not acl["Grants"] or any(
            g["Grantee"].get("Type") != "CanonicalUser" or g["Grantee"].get("ID") != owner
            for g in acl["Grants"]
        ):
            raise ValueError("Private owner-only B2 bucket unconfirmed")
    check_reserve()
    try:
        head = client.head_object(**location)
    except client.exceptions.ClientError as exc:
        if (exc.response["ResponseMetadata"]["HTTPStatusCode"] != 404
                or exc.response["Error"]["Code"] not in {"404", "NotFound", "NoSuchKey"}):
            raise
        head = None
    if head is None:
        if not allow_new:
            raise ValueError("A new B2 checkpoint requires existing write and list permissions")
        # A hidden current version can make HEAD return 404. Check versions
        # before publication so an ambiguity never creates a second generation.
        current_storage = check_reserve()
        assert_no_remote_version(client)
        if current_storage < GZIP_BYTES:
            raise ValueError("Insufficient verified free B2 storage")
        packed = build(reader())
        if check_reserve() < GZIP_BYTES:
            raise ValueError("Insufficient verified free B2 storage before upload")
        reserve_upload()
        check_reserve()
        assert_no_remote_version(client)
        if check_reserve() < GZIP_BYTES:
            raise ValueError("Insufficient verified free B2 storage before upload")
        put = client.put_object(**location, Body=packed, ContentType="application/gzip",
                                ServerSideEncryption="AES256", ContentLength=len(packed),
                                ContentMD5=base64.b64encode(hashlib.md5(packed, usedforsecurity=False).digest()).decode("ascii"))
        version = put.get("VersionId")
    else:
        if head.get("ContentLength") != GZIP_BYTES or head.get("ServerSideEncryption") != "AES256":
            raise ValueError("Existing checkpoint metadata conflicts with the verified receipt")
        version = head.get("VersionId")
    if not isinstance(version, str) or not version or version == "null":
        raise ValueError("B2 object version not confirmed")
    location["VersionId"] = version
    check_reserve()
    download = client.get_object(**location)
    if download.get("VersionId") != version or download.get("ContentLength") != GZIP_BYTES:
        download["Body"].close()
        raise ValueError("B2 download version or length differs from the receipt")
    with closing(download["Body"]) as body:
        packed = body.read(GZIP_BYTES + 1)
    if len(packed) != GZIP_BYTES or hashlib.sha256(packed).hexdigest() != GZIP_SHA:
        raise ValueError("Compressed B2 content differs from the independent source receipt")
    counts = verify_download({**download, "Body": io.BytesIO(packed)},
                             SQL_SHA, SQL_BYTES, require_compact=True)
    if counts != {"bob_"+t: n for t, _, _, n in TABLES}:
        raise ValueError("Restored counts differ from the independent source receipt")
    return {"created": head is None, "remoteRestoreVerified": True, "sourceSha256": SQL_SHA,
            "sourceBytes": SQL_BYTES, "gzipSha256": GZIP_SHA, "gzipBytes": GZIP_BYTES,
            "objectVersionId": version, "counts": counts, "scope": "20261203-staging-only"}


if __name__ == "__main__":
    try:
        if os.environ.get("DIGEST") != SQL_SHA:
            raise ValueError("Unknown journal source receipt")
        # A mobile terminal can insert a line break when the displayed key wraps.
        key = os.environ["B2_APPLICATION_KEY"].strip().replace("\r", "").replace("\n", "")
        if not key or not key.isascii() or not key.isprintable() or " " in key:
            raise ValueError("Invalid journal key format")
        os.environ["B2_APPLICATION_KEY"] = key
        checkpoint = os.environ.get("JOURNAL_MODE") == "journal-checkpoint"
        proof = os.environ.get("JOURNAL_FREE_RESERVE")

        def recheck_reserve():
            return free_reserve(proof, datetime.now(timezone.utc))

        if checkpoint:
            reserve = recheck_reserve()
        scope = inspect_access()
        print(json.dumps({"journalAccess": scope}, sort_keys=True))
        if checkpoint:
            if not all(scope[k] for k in ("regionMatches","bucketAllowed","prefixAllowed","readFiles")):
                raise ValueError("B2 key does not cover the fixed journal target")
            result = archive(journal_client(), read_turso, reserve,
                             allow_new=scope["listFiles"] and scope["writeFiles"],
                             recheck_reserve=recheck_reserve)
            print(json.dumps(result, sort_keys=True))
    except Exception as exc:
        # No provider response bodies, SQL literals, URLs or credentials in CI.
        metadata = (getattr(exc, "response", None) or {}).get("ResponseMetadata", {})
        print("Journal checkpoint blocked:", type(exc).__name__, metadata.get("HTTPStatusCode", getattr(exc, "code", "")))
        raise SystemExit(1) from None
