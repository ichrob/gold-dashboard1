"""Compress an exported D1 SQL snapshot, verify B2 readback and restore locally."""
import argparse
import gzip
import hashlib
import io
import os
import re
import sqlite3
import tempfile
from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path


def restore(dump, directory, *, require_compact=False):
    with sqlite3.connect(Path(directory) / "restored.sqlite") as db:
        db.executescript(dump.decode("utf-8"))
        required = {"bob_operations_v1", "bob_operation_codes_v1",
                    "bob_repairs_v1", "bob_status_views_v1"}
        tables = {r[0] for r in db.execute("SELECT name FROM sqlite_schema WHERE type='table'")}
        compact = {"bob_health_samples_v2", "bob_health_flags_v2"}
        if require_compact or compact & tables:
            required |= compact
        if not required <= tables:
            raise ValueError("Missing operational tables")
        if db.execute("PRAGMA integrity_check").fetchall() != [("ok",)]:
            raise ValueError("SQLite integrity check failed")
        if db.execute("PRAGMA foreign_key_check").fetchone():
            raise ValueError("Foreign key check failed")
        if compact <= tables:
            invalid = db.execute("""
                SELECT 1 FROM bob_health_samples_v2 s
                JOIN bob_operations_v1 e ON e.id=s.event_id
                WHERE e.stage!='health' OR e.observed!=s.observed OR json_type(s.flags)!='array'
                  OR json_array_length(s.flags)=0 OR json_array_length(s.flags)!=(
                    SELECT count(DISTINCT j.value->>0) FROM json_each(s.flags) j)
                  OR json_array_length(s.flags)!=(
                    SELECT count(*) FROM bob_health_flags_v2 f WHERE f.flags=s.flags)
                  OR EXISTS (SELECT 1 FROM json_each(s.flags) j WHERE NOT EXISTS (
                    SELECT 1 FROM bob_health_flags_v2 f WHERE f.flags=s.flags
                    AND f.code=j.value->>0 AND f.good=j.value->>1 AND f.bad=j.value->>2))
                  OR EXISTS (SELECT 1 FROM bob_operation_codes_v1 c WHERE c.event_id=s.event_id)
                LIMIT 1""").fetchone()
            if invalid:
                raise ValueError("Incomplete compact journal references")
        verify_health_evidence(db, compact <= tables)
        return {table: db.execute(f"SELECT count(*) FROM {table}").fetchone()[0]
                for table in sorted(required)}


def verify_health_evidence(db, has_compact):
    """Compare derived evidence to original health events, including multiplicity.

    Mirrors the writer's text-code filter, v2 good-bit and grouped OR semantics.
    Older good codes retain their zero good bit; no historical rows are repaired.
    An inconsistent snapshot must fail verification, not silently normalize.
    """
    compact_rows = """
        UNION ALL
        SELECT f.code,s.observed,s.event_id,f.good,f.bad,-1
        FROM bob_health_samples_v2 s
        JOIN bob_health_flags_v2 f ON f.flags=s.flags
    """ if has_compact else ""
    mismatch = db.execute("""
        WITH bits AS (
          SELECT e.id event_id,e.observed,j.value code,
                 coalesce(json_extract(e.event,'$.payload.evidenceVersion')=2,0) good,0 bad
          FROM bob_operations_v1 e,json_each(e.event,'$.payload.goodCodes') j
          WHERE e.stage='health' AND j.type='text'
          UNION ALL
          SELECT e.id,e.observed,j.value,0,1
          FROM bob_operations_v1 e,json_each(e.event,'$.payload.badCodes') j
          WHERE e.stage='health' AND j.type='text'
        ), expected AS (
          SELECT code,observed,event_id,max(good) good,max(bad) bad
          FROM bits GROUP BY code,observed,event_id
        ), compared AS (
          SELECT code,observed,event_id,good,bad,1 delta FROM expected
          UNION ALL
          SELECT code,observed,event_id,good,bad,-1 FROM bob_operation_codes_v1
    """ + compact_rows + """
        )
        SELECT 1 FROM compared GROUP BY code,observed,event_id,good,bad
        HAVING sum(delta) != 0 LIMIT 1
    """).fetchone()
    if mismatch:
        raise ValueError("Journal health evidence differs from original events")


def verify_download(download, digest, size, *, require_compact):
    with closing(download["Body"]) as body:
        if download.get("ServerSideEncryption") != "AES256":
            raise ValueError("B2 server-side encryption unconfirmed")
        with gzip.GzipFile(fileobj=body) as archive:
            restored = archive.read(size + 1)
    if len(restored) != size or hashlib.sha256(restored).hexdigest() != digest:
        raise ValueError("Archive content differs from source manifest")
    with tempfile.TemporaryDirectory() as after:
        return restore(restored, after, require_compact=require_compact)


def require_download_reserve(proof, now, gzip_size):
    """Fresh same-UTC-day account-level reserve, observed by the owner."""
    try:
        stamp, storage, download = proof.split(",")
        at = datetime.fromisoformat(stamp.replace("Z", "+00:00"))
        if (at.tzinfo is None or not storage.isascii() or not storage.isdecimal()
                or not download.isascii() or not download.isdecimal()):
            raise ValueError
        at = at.astimezone(timezone.utc)
        if (at > now or at.date() != now.date()
                or (now - at).total_seconds() > 600 or int(download) < gzip_size):
            raise ValueError
    except (AttributeError, ValueError, OverflowError):
        raise ValueError("Current provider download/storage reserve evidence required") from None


def restore_version(client, location, version_id, digest, size, *, gzip_digest, gzip_size, reserve_proof):
    """Read only the recorded version and check both independent byte receipts."""
    if not isinstance(version_id, str) or not version_id.strip() or version_id.strip() == "null":
        raise ValueError("An immutable archive version is required")
    if (not isinstance(digest, str) or not re.fullmatch("[a-f0-9]{64}", digest)
            or type(size) is not int or size <= 0
            or not isinstance(gzip_digest, str) or not re.fullmatch("[a-f0-9]{64}", gzip_digest)
            or type(gzip_size) is not int or gzip_size <= 0):
        raise ValueError("Complete independent source and gzip receipt required")
    require_download_reserve(reserve_proof, datetime.now(timezone.utc), gzip_size)
    download = client.get_object(**location, VersionId=version_id)
    with closing(download["Body"]) as body:
        if download.get("VersionId") != version_id:
            raise ValueError("Archive version differs from the independent receipt")
        if download.get("ServerSideEncryption") != "AES256":
            raise ValueError("B2 server-side encryption unconfirmed")
        if download.get("ContentLength") != gzip_size:
            raise ValueError("Compressed archive length differs from the independent receipt")
        packed = body.read(gzip_size + 1)
    if len(packed) != gzip_size or hashlib.sha256(packed).hexdigest() != gzip_digest:
        raise ValueError("Compressed archive content differs from the independent receipt")
    return verify_download({**download, "Body": io.BytesIO(packed)}, digest, size, require_compact=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("snapshot", type=Path, nargs="?")
    parser.add_argument("--restore-sha256", help="Restore only, using an independent source digest")
    parser.add_argument("--source-bytes", type=int, help="Uncompressed size from source manifest")
    parser.add_argument("--version-id", help="Immutable B2 version from the independent receipt (restore only)")
    parser.add_argument("--gzip-sha256", help="Compressed SHA-256 from independent receipt")
    parser.add_argument("--gzip-bytes", type=int, help="Compressed size from independent receipt")
    parser.add_argument("--bucket", required=True)
    parser.add_argument("--require-compact", action="store_true",
                        help="Require both compact journal tables in the snapshot")
    args = parser.parse_args()
    if args.version_id is not None and (args.restore_sha256 is None or not args.version_id.strip() or args.version_id == "null"):
        parser.error("--version-id requires restore-only mode and an immutable version")
    if args.version_id is not None:
        if (not args.gzip_sha256 or not re.fullmatch("[a-f0-9]{64}", args.gzip_sha256)
                or args.gzip_bytes is None or args.gzip_bytes <= 0):
            parser.error("Pinned restore requires --gzip-sha256 and --gzip-bytes")
    elif args.gzip_sha256 is not None or args.gzip_bytes is not None:
        parser.error("Compressed receipt requires --version-id")
    import boto3
    from botocore.config import Config
    from botocore.exceptions import ClientError
    if args.restore_sha256 is not None:
        if (args.snapshot or not re.fullmatch("[a-f0-9]{64}", args.restore_sha256)
                or args.source_bytes is None or args.source_bytes <= 0):
            parser.error("Restore-only requires an independent SHA-256 and positive source size")
        digest, size = args.restore_sha256, args.source_bytes
    else:
        if not args.snapshot or args.source_bytes is not None:
            parser.error("Supply a snapshot or --restore-sha256 with --source-bytes")
        source = args.snapshot.read_bytes()
        digest, size = hashlib.sha256(source).hexdigest(), len(source)
        with tempfile.TemporaryDirectory() as before:
            counts = restore(source, before, require_compact=args.require_compact)
    key = f"bob/operations/{digest}.sql.gz"
    client = boto3.client("s3", endpoint_url=os.environ["B2_ENDPOINT"],
                          region_name=os.environ["B2_REGION"],
                          aws_access_key_id=os.environ["B2_KEY_ID"],
                          aws_secret_access_key=os.environ["B2_APPLICATION_KEY"],
                          **({"config": Config(retries={"total_max_attempts": 1})}
                             if args.version_id is not None else {}))
    location = {"Bucket": args.bucket, "Key": key}
    if args.restore_sha256 is not None:
        if args.version_id is not None:
            counts = restore_version(client, location, args.version_id, digest, size,
                                     gzip_digest=args.gzip_sha256, gzip_size=args.gzip_bytes,
                                     reserve_proof=os.environ.get("JOURNAL_FREE_RESERVE"))
            print(key, "pinned-version-verified", counts)
        else:
            print(key, "current-version-only", verify_download(client.get_object(**location), digest, size, require_compact=True))
        return
    try:
        download = client.get_object(**location)
    except ClientError as error:
        if (error.response["ResponseMetadata"]["HTTPStatusCode"] != 404
                or error.response.get("Error", {}).get("Code") not in {"NoSuchKey", "404", "NotFound"}):
            raise
        client.put_object(**location, Body=gzip.compress(source, mtime=0),
                          ContentType="application/gzip", ServerSideEncryption="AES256")
        download = client.get_object(**location)
    del source
    if verify_download(download, digest, size, require_compact=args.require_compact) != counts:
        raise ValueError("Restored table counts differ")
    print(key, counts)


if __name__ == "__main__":
    main()
