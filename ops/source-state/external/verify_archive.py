"""Compress an exported D1 SQL snapshot, verify B2 readback and restore locally."""
import argparse
import gzip
import hashlib
import os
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
        return {table: db.execute(f"SELECT count(*) FROM {table}").fetchone()[0]
                for table in sorted(required)}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("snapshot", type=Path)
    parser.add_argument("--bucket", required=True)
    parser.add_argument("--require-compact", action="store_true",
                        help="Require both compact journal tables in the snapshot")
    args = parser.parse_args()
    import boto3
    from botocore.exceptions import ClientError
    source = args.snapshot.read_bytes()
    digest = hashlib.sha256(source).hexdigest()
    key = f"bob/operations/{digest}.sql.gz"
    with tempfile.TemporaryDirectory() as before:
        counts = restore(source, before, require_compact=args.require_compact)
    client = boto3.client("s3", endpoint_url=os.environ["B2_ENDPOINT"],
                          region_name=os.environ["B2_REGION"],
                          aws_access_key_id=os.environ["B2_KEY_ID"],
                          aws_secret_access_key=os.environ["B2_APPLICATION_KEY"])
    location = {"Bucket": args.bucket, "Key": key}
    size = len(source)
    try:
        download = client.get_object(**location)
    except ClientError as error:
        if (error.response["ResponseMetadata"]["HTTPStatusCode"] != 404
                or error.response.get("Error", {}).get("Code") not in {"NoSuchKey", "404", "NotFound"}):
            raise
        client.put_object(**location, Body=gzip.compress(source, mtime=0),
                          ContentType="application/gzip")
        download = client.get_object(**location)
    del source
    with closing(download["Body"]) as body, gzip.GzipFile(fileobj=body) as archive:
        restored = archive.read(size + 1)
    if len(restored) != size or hashlib.sha256(restored).hexdigest() != digest:
        raise ValueError("Archive content differs from source")
    with tempfile.TemporaryDirectory() as after:
        if restore(restored, after, require_compact=args.require_compact) != counts:
            raise ValueError("Restored table counts differ")
    print(key, counts)


if __name__ == "__main__":
    main()
