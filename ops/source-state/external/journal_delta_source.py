"""Read one fixed immutable source object without exposing journal payloads."""
from contextlib import closing
from datetime import datetime, timezone
from hashlib import sha256
import json
import os
from pathlib import Path
import re
import sys

from verify_archive import require_download_reserve

BUCKET = "ichrob-bob-operations-archive"
MAX_BYTES = 8 * 1024 * 1024


def fetch_source(client, digest, size, version, reserve):
    if not re.fullmatch("[0-9a-f]{64}", digest) or not 0 < size <= MAX_BYTES:
        raise ValueError("Invalid independent D1 receipt")
    if not version.strip() or version != version.strip() or version == "null":
        raise ValueError("Immutable source version required")
    require_download_reserve(reserve, datetime.now(timezone.utc), size)
    result = client.get_object(Bucket=BUCKET, Key=f"bob/operations/source-{digest}.json", VersionId=version)
    with closing(result["Body"]) as body:
        if (result.get("VersionId") != version or result.get("ServerSideEncryption") != "AES256"
                or result.get("ContentLength") != size):
            raise ValueError("Source object disagrees with version, encryption or length receipt")
        raw = body.read(size + 1)
    if len(raw) != size or sha256(raw).hexdigest() != digest:
        raise ValueError("Source content disagrees with independent D1 receipt")
    return raw


def download_inputs(client, digest, size, version, reserve, folder):
    raw = fetch_source(client, digest, size, version, reserve)
    source = json.loads(raw)
    if isinstance(source, dict) and source.get("format") not in {"bob-journal-members-v1", "bob-journal-kv-only-v1"}:
        if source.get("format") != "bob-journal-chain-v2":
            raise ValueError("Unknown manifest format")
        slices = source.get("slices")
        if not isinstance(slices, list) or not 1 <= len(slices) <= 8:
            raise ValueError("Invalid manifest length")
        total = size
        seen = {digest}
        for s in slices:
            sha, length, revision = s["sourceSha256"], s["sourceBytes"], s["sourceVersion"]
            if (not isinstance(sha, str) or not re.fullmatch("[0-9a-f]{64}", sha)
                    or sha in seen or type(length) is not int or length < 1
                    or not isinstance(revision, str) or not re.fullmatch("[A-Za-z0-9_-]{1,256}", revision)
                    or revision == "null"):
                raise ValueError("Invalid or repeated slice object")
            seen.add(sha)
            total += length
        if total > MAX_BYTES:
            raise ValueError("Source bundle over download bound")
        for index, s in enumerate(slices):
            require_download_reserve(reserve, datetime.now(timezone.utc), total)
            data = fetch_source(client, s["sourceSha256"], s["sourceBytes"], s["sourceVersion"], reserve)
            with (folder / ("journal-source.json." + str(index))).open("xb") as f:
                f.write(data)
    with (folder / "journal-source.json").open("xb") as f:
        f.write(raw)


if __name__ == "__main__":
    import boto3
    from botocore.config import Config
    try:
        os.umask(0o077)
        client = boto3.client("s3", endpoint_url="https://s3.eu-central-003.backblazeb2.com",
                              region_name="eu-central-003", aws_access_key_id=os.environ["B2_KEY_ID"],
                              aws_secret_access_key=os.environ["B2_APPLICATION_KEY"],
                              config=Config(retries={"total_max_attempts": 1}))
        download_inputs(client, os.environ["SOURCE_DIGEST"], int(os.environ["SOURCE_BYTES"]),
                        os.environ["SOURCE_VERSION"], os.environ["JOURNAL_FREE_RESERVE"],
                        Path(os.environ["RUNNER_TEMP"]))
    except Exception as exc:
        print("Source verification failed:", type(exc).__name__, file=sys.stderr)
        raise SystemExit(1)
