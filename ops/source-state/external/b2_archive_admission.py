"""Optional B2 archive admission, shared by the existing external archive owner.

No scheduler, live credentials, Render dependency or automatic ledger setup.
The owner must independently prove the account-wide upper usage, actual
zero-cost caps (including download billing), event-notification status and
single-authority coverage. A receipt is not a provider API or billing hardcap.
All participating external producers must use the SAME private ledger.
Reservations are deliberately not refunded or reset automatically.
"""
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
import hashlib
import io
import json
import re
from contextlib import closing


STORAGE_LIMIT = 8_000_000_000
STORAGE_WARNING = 7_000_000_000
MAX_DAILY_DOWNLOAD = 1_000_000_000
MAX_ARCHIVE_BYTES = 16 * 1024 * 1024
MAX_SOURCE_BYTES = 128 * 1024 * 1024
MAX_RECEIPT_AGE = timedelta(minutes=5)


# Apply these statements explicitly on an existing verified free, external
# libSQL/SQLite account ledger. Never on Render. Provision one row with the
# owner-verified account scope; do not auto-create/reset it from a caller.
DDL = (
    """CREATE TABLE IF NOT EXISTS bob_b2_budget_scope_v1 (
        singleton INTEGER PRIMARY KEY CHECK(singleton=1),
        account_scope TEXT NOT NULL
    )""",
    """CREATE TABLE IF NOT EXISTS bob_b2_budget_claim_v1 (
        reservation_id TEXT PRIMARY KEY,
        account_scope TEXT NOT NULL,
        original_sha TEXT,
        observed_epoch INTEGER NOT NULL,
        reserved_epoch INTEGER NOT NULL,
        upload_bytes INTEGER NOT NULL CHECK(upload_bytes>=0),
        download_bytes INTEGER NOT NULL CHECK(download_bytes>=0),
        UNIQUE(account_scope, original_sha)
    )""",
)

_SCOPE = re.compile(r"[A-Za-z0-9_-]{1,128}")
_SHA = re.compile(r"[a-f0-9]{64}")


def _exact_json(raw, fields):
    if not isinstance(raw, bytes) or len(raw) > 8192:
        raise ValueError("Invalid private receipt size")

    def unique(pairs):
        result = {}
        for key, value in pairs:
            if key in result:
                raise ValueError("Duplicate receipt field")
            result[key] = value
        return result

    obj = json.loads(raw, object_pairs_hook=unique)
    if not isinstance(obj, dict) or set(obj) != set(fields):
        raise ValueError("Incomplete private receipt")
    return obj


@dataclass(frozen=True)
class B2Usage:
    account_scope: str
    observed_at: datetime
    storage_bytes_upper: int
    daily_download_bytes_remaining: int
    monthly_free_download_bytes_remaining: int
    daily_class_b_requests_remaining: int
    daily_class_c_requests_remaining: int
    account_wide_verified: bool
    zero_cost_caps_verified: bool
    class_d_disabled_verified: bool
    all_writers_covered: bool
    external_free_execution_verified: bool

    @classmethod
    def from_json(cls, raw):
        """Accept only an exact private owner receipt, without implicit defaults."""
        obj = _exact_json(raw, cls.__dataclass_fields__)
        if not isinstance(obj["observed_at"], str):
            raise ValueError("Invalid receipt clock")
        obj["observed_at"] = datetime.fromisoformat(obj["observed_at"].replace("Z", "+00:00"))
        return cls(**obj)


def admission(usage, account_scope, now, *, upload_bytes, download_bytes):
    if not isinstance(usage, B2Usage):
        return "quota-evidence-missing"
    if (not isinstance(account_scope, str) or not _SCOPE.fullmatch(account_scope)
            or usage.account_scope != account_scope):
        return "account-scope-mismatch"
    if any(not isinstance(t, datetime) or t.utcoffset() is None
           for t in (now, usage.observed_at)):
        return "invalid-clock"
    now, observed = now.astimezone(timezone.utc), usage.observed_at.astimezone(timezone.utc)
    if (observed > now or now - observed > MAX_RECEIPT_AGE
            or observed.date() != now.date()):
        return "quota-evidence-stale"
    if not all(value is True for value in (
            usage.account_wide_verified, usage.zero_cost_caps_verified,
            usage.class_d_disabled_verified, usage.all_writers_covered,
            usage.external_free_execution_verified)):
        return "free-coverage-unconfirmed"
    values = (usage.storage_bytes_upper, usage.daily_download_bytes_remaining,
              usage.monthly_free_download_bytes_remaining, usage.daily_class_b_requests_remaining,
              usage.daily_class_c_requests_remaining, upload_bytes, download_bytes)
    if any(type(v) is not int or not 0 <= v <= 10**15 for v in values):
        return "invalid-usage"
    if not 0 < download_bytes <= MAX_ARCHIVE_BYTES or upload_bytes not in (0, download_bytes):
        return "invalid-transfer-bound"
    if usage.storage_bytes_upper > STORAGE_LIMIT or (
            upload_bytes and usage.storage_bytes_upper + upload_bytes > STORAGE_LIMIT):
        return "storage-cap"
    if download_bytes > min(MAX_DAILY_DOWNLOAD, usage.daily_download_bytes_remaining,
                            usage.monthly_free_download_bytes_remaining):
        return "download-cap"
    # Both modes reserve a GetObject and a GetBucketAcl. Publication can
    # also ListObjectVersions, even if readback reuses an existing object.
    if (usage.daily_class_b_requests_remaining < 1
            or usage.daily_class_c_requests_remaining < (2 if upload_bytes else 1)):
        return "request-cap"
    return "allowed"


def reserve(execute, usage, account_scope, reservation_id, original_sha, *,
            upload_bytes, download_bytes, now=None):
    """Consume one bounded attempt, using one atomic autocommit INSERT.

    `execute` is the already configured private libSQL executor, returning
    typed rows like history_turso_index.execute(..., want_rows=True).
    The database clock also checks receipt expiry. An ambiguous response or
    duplicate claim NEVER grants a retry, and old claims count conservatively
    until the owner reconciles them with all in-flight operations.
    """
    now = datetime.now(timezone.utc) if now is None else now
    outcome = admission(usage, account_scope, now, upload_bytes=upload_bytes,
                        download_bytes=download_bytes)
    if outcome != "allowed":
        return outcome
    if (not isinstance(reservation_id, str) or not _SCOPE.fullmatch(reservation_id)
            or not isinstance(original_sha, str) or not _SHA.fullmatch(original_sha)):
        return "invalid-claim-identity"
    observed = usage.observed_at.astimezone(timezone.utc)
    epoch = int(observed.timestamp())
    expiry = int((observed + MAX_RECEIPT_AGE).timestamp())
    # A read-only claim has no publish identity, and still consumes download
    # reserve. A publish claim is unique for its original content across all
    # categories handled by this ledger. Count the worst-case requests for
    # every retained claim, including those with ambiguous provider outcomes.
    sql = """INSERT INTO bob_b2_budget_claim_v1
        (reservation_id, account_scope, original_sha, observed_epoch,
         reserved_epoch, upload_bytes, download_bytes)
        SELECT ?, ?, ?, ?, CAST(strftime('%s','now') AS INTEGER), ?, ?
        WHERE EXISTS (SELECT 1 FROM bob_b2_budget_scope_v1
                      WHERE singleton=1 AND account_scope=?)
          AND CAST(strftime('%s','now') AS INTEGER) BETWEEN ? AND ?
          AND strftime('%Y-%m-%d','now')=?
          AND NOT EXISTS (SELECT 1 FROM bob_b2_budget_claim_v1 WHERE account_scope<>?)
          AND COALESCE((SELECT SUM(upload_bytes) FROM bob_b2_budget_claim_v1),0) + ? <= ?
          AND COALESCE((SELECT SUM(download_bytes) FROM bob_b2_budget_claim_v1),0) + ? <= ?
          AND (SELECT COUNT(*) FROM bob_b2_budget_claim_v1) + 1 <= ?
          AND COALESCE((SELECT SUM(CASE WHEN upload_bytes > 0 THEN 2 ELSE 1 END)
                        FROM bob_b2_budget_claim_v1),0) + ? <= ?
        ON CONFLICT DO NOTHING
        RETURNING reservation_id"""
    params = (reservation_id, account_scope, original_sha if upload_bytes else None,
              epoch, upload_bytes, download_bytes, account_scope, epoch, expiry,
              observed.date().isoformat(), account_scope, upload_bytes,
              STORAGE_LIMIT - usage.storage_bytes_upper, download_bytes,
              min(MAX_DAILY_DOWNLOAD, usage.daily_download_bytes_remaining,
                  usage.monthly_free_download_bytes_remaining),
              usage.daily_class_b_requests_remaining, 2 if upload_bytes else 1,
              usage.daily_class_c_requests_remaining)
    # history_turso_index.execute only supports str/int bind parameters.
    # SQL NULL for a read-only claim is explicit, not an untyped libSQL value.
    if upload_bytes == 0:
        sql = sql.replace("SELECT ?, ?, ?, ?,", "SELECT ?, ?, NULL, ?,", 1)
        params = params[:2] + params[3:]
    rows = execute(sql, params, want_rows=True)
    if rows == [[{"type": "text", "value": reservation_id}]]:
        return "reserved"
    if rows == []:
        return "reservation-denied"
    raise RuntimeError("Unconfirmed B2 reservation")


def archive_route(*, finalized, original_verified, archive_rights_verified,
                  inventory_verified, existing_reference_verified, owner_authorized,
                  independent_backup=False):
    """Route only finalized evidence; this does not authorize a provider call."""
    if not all(v is True for v in (finalized, original_verified,
                                   archive_rights_verified, inventory_verified, owner_authorized)):
        return "keep-existing-authority"
    if type(existing_reference_verified) is not bool or type(independent_backup) is not bool:
        return "keep-existing-authority"
    if existing_reference_verified is True and independent_backup is not True:
        return "reuse-existing-reference"
    return "b2-guarded-candidate"


def source_admission(raw, digest, size, now=None):
    """Bind an existing owner's cross-provider decision to the exact source."""
    fields = ("source_sha256", "source_bytes", "observed_at", "finalized", "original_verified",
              "archive_rights_verified", "inventory_verified",
              "existing_reference_verified", "owner_authorized", "independent_backup")
    proof = _exact_json(raw, fields)
    if (not isinstance(digest, str) or not _SHA.fullmatch(digest)
            or type(size) is not int or not 0 < size <= MAX_SOURCE_BYTES
            or proof.pop("source_sha256") != digest
            or type(proof["source_bytes"]) is not int or proof.pop("source_bytes") != size):
        return "source-identity-mismatch"
    stamp = proof.pop("observed_at")
    if not isinstance(stamp, str):
        return "source-inventory-stale"
    try:
        stamp = datetime.fromisoformat(stamp.replace("Z", "+00:00"))
    except ValueError:
        return "source-inventory-stale"
    now = datetime.now(timezone.utc) if now is None else now
    if stamp.utcoffset() is None or now.utcoffset() is None:
        return "source-inventory-stale"
    stamp, now = stamp.astimezone(timezone.utc), now.astimezone(timezone.utc)
    if not (timedelta(0) <= now - stamp <= MAX_RECEIPT_AGE and stamp.date() == now.date()):
        return "source-inventory-stale"
    return archive_route(**proof)


def _private_owner(client, bucket, expected_owner):
    acl = client.get_bucket_acl(Bucket=bucket)
    owner = acl["Owner"]["ID"]
    grants = acl["Grants"]
    if (not owner or owner != expected_owner or not grants
            or any(g["Grantee"].get("Type") != "CanonicalUser"
                   or g["Grantee"].get("ID") != owner for g in grants)):
        raise ValueError("Private bucket ownership unconfirmed")


def _read_version(client, location, version, gzip_sha, gzip_bytes, check_fresh, verify, *, created):
    if not isinstance(version, str) or not version.strip() or version.strip() != version or version == "null":
        raise ValueError("Immutable version unconfirmed")
    if check_fresh() != "allowed":
        raise RuntimeError("B2 quota evidence expired before readback")
    download = client.get_object(**location, VersionId=version)
    with closing(download["Body"]) as body:
        if (download.get("VersionId") != version or download.get("ContentLength") != gzip_bytes
                or download.get("ServerSideEncryption") != "AES256"):
            raise ValueError("Archive readback metadata differs")
        restored = body.read(gzip_bytes + 1)
    if len(restored) != gzip_bytes or hashlib.sha256(restored).hexdigest() != gzip_sha:
        raise ValueError("Archive readback content differs")
    return {"created": created, "objectVersionId": version,
            "gzipSha256": gzip_sha, "gzipBytes": gzip_bytes,
            "counts": verify({**download, "Body": io.BytesIO(restored)})}


def list_first_page_versions(client, bucket, key):
    """Read the complete ungrouped first page or reject an ambiguous result."""
    max_keys = 2
    objects = client.list_object_versions(Bucket=bucket,
                                          Prefix=key, MaxKeys=max_keys)
    if not isinstance(objects, dict):
        raise ValueError("Ambiguous archive versions")
    versions = objects.get("Versions", [])
    markers = objects.get("DeleteMarkers", [])
    # This request asks for the first page without markers or grouping.
    # Some S3 implementations echo omitted string fields as empty strings.
    paging_fields = ("KeyMarker", "VersionIdMarker", "NextKeyMarker",
                     "NextVersionIdMarker", "Delimiter")
    response_max_keys = objects.get("MaxKeys", max_keys)
    if (objects.get("IsTruncated") is not False
            or any(objects.get(field, "") != "" for field in paging_fields)
            or objects.get("CommonPrefixes", []) != []
            or type(response_max_keys) is not int or response_max_keys != max_keys
            or objects.get("Name", bucket) != bucket
            or objects.get("Prefix", key) != key
            or not isinstance(markers, list) or markers
            or not isinstance(versions, list) or len(versions) > 1):
        raise ValueError("Ambiguous archive versions")
    return versions


def guarded_publish(client, location, packed, original_sha, *, expected_owner, claim, check_fresh, verify):
    """Use one pre-reserved attempt; never create a second hidden/current version.

    The caller binds claim to the exact payload length, a private provider
    account and an exclusive existing writer. Its B2 client must disable SDK
    retries. verify receives the independently read back compressed bytes.
    No deletion, second upload, fallback, or assumption of current version.
    """
    if (not isinstance(packed, bytes) or not 0 < len(packed) <= MAX_ARCHIVE_BYTES
            or not isinstance(original_sha, str) or not _SHA.fullmatch(original_sha)
            or not location.get("Key", "").endswith("/" + original_sha + ".sql.gz")):
        raise ValueError("Invalid immutable archive identity")
    if claim(original_sha, len(packed)) != "reserved":
        raise RuntimeError("B2 quota claim denied")
    if check_fresh() != "allowed":
        raise RuntimeError("B2 quota evidence expired before bucket verification")
    _private_owner(client, location["Bucket"], expected_owner)
    if check_fresh() != "allowed":
        raise RuntimeError("B2 quota evidence expired before version listing")
    versions = list_first_page_versions(client, location["Bucket"], location["Key"])
    if versions:
        v = versions[0]
        if (not isinstance(v, dict) or v.get("Key") != location["Key"] or v.get("IsLatest") is not True
                or v.get("Size") != len(packed)):
            raise ValueError("Existing archive identity differs")
        version = v.get("VersionId")
    else:
        if check_fresh() != "allowed":
            raise RuntimeError("B2 quota evidence expired before upload")
        reply = client.put_object(**location, Body=packed, ContentLength=len(packed),
                                  ContentType="application/gzip", ServerSideEncryption="AES256")
        version = reply.get("VersionId")
    return _read_version(client, location, version, hashlib.sha256(packed).hexdigest(),
                         len(packed), check_fresh, verify, created=not versions)


def guarded_restore(client, location, version, original_sha, gzip_sha, gzip_bytes, *,
                    expected_owner, claim, check_fresh, verify):
    """Grant a separately budgeted read of exactly one independently known version."""
    if (not isinstance(original_sha, str) or not _SHA.fullmatch(original_sha)
            or not location.get("Key", "").endswith("/" + original_sha + ".sql.gz")
            or not isinstance(gzip_sha, str) or not _SHA.fullmatch(gzip_sha)
            or type(gzip_bytes) is not int or not 0 < gzip_bytes <= MAX_ARCHIVE_BYTES
            or not isinstance(version, str) or not version.strip()
            or version.strip() != version or version == "null"):
        raise ValueError("Invalid independent version receipt")
    if claim(original_sha, gzip_bytes) != "reserved":
        raise RuntimeError("B2 quota claim denied")
    if check_fresh() != "allowed":
        raise RuntimeError("B2 quota evidence expired before bucket verification")
    _private_owner(client, location["Bucket"], expected_owner)
    return _read_version(client, location, version, gzip_sha, gzip_bytes,
                         check_fresh, verify, created=False)
