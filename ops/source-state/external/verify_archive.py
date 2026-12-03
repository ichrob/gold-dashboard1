"""Compress an exported D1 SQL snapshot, verify B2 readback and restore locally."""
import argparse
import gzip
import hashlib
import os
import re
import sqlite3
import tempfile
from contextlib import closing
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


def restore_version(client, location, version_id, digest, size):
    """Read exactly the independently recorded version; never upload or retry."""
    if not isinstance(version_id, str) or not version_id.strip() or version_id == "null":
        raise ValueError("An immutable archive version is required")
    download = client.get_object(**location, VersionId=version_id)
    if download.get("VersionId") != version_id:
        download["Body"].close()
        raise ValueError("Archive version differs from the independent receipt")
    return verify_download(download, digest, size, require_compact=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("snapshot", type=Path, nargs="?")
    parser.add_argument("--restore-sha256", help="Restore only, using an independent source digest")
    parser.add_argument("--source-bytes", type=int, help="Uncompressed size from source manifest")
    parser.add_argument("--version-id", help="Immutable B2 version from the independent receipt (restore only)")
    parser.add_argument("--bucket", required=True)
    parser.add_argument("--require-compact", action="store_true",
                        help="Require both compact journal tables in the snapshot")
    args = parser.parse_args()
    if args.version_id is not None and (args.restore_sha256 is None or not args.version_id.strip() or args.version_id == "null"):
        parser.error("--version-id requires restore-only mode and an immutable version")
    import boto3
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
                          aws_secret_access_key=os.environ["B2_APPLICATION_KEY"])
    location = {"Bucket": args.bucket, "Key": key}
    if args.restore_sha256 is not None:
        if args.version_id is not None:
            counts = restore_version(client, location, args.version_id, digest, size)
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
