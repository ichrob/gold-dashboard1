"""Bounded, encrypted R2 transfer pilot. Not connected to a live worker.

A dedicated, verified private Standard bucket and real account-wide durable
budget reservation are prerequisites. Never delete a source, overwrite an
object, create a bucket, enable billing or authorize an actual DB restore.
"""
import hashlib
import re
import tempfile
from pathlib import Path

import drive_archive_encryption as sealing
from r2_archive_admission import MAX_PILOT_BYTES


def digest(path):
    with Path(path).open("rb") as stream:
        result = hashlib.sha256()
        while block := stream.read(1024 * 1024):
            result.update(block)
        return result.hexdigest()


class SingleRequestR2:
    """Dedicated S3 client per operation, explicit credentials, no SDK retries.

    The before-send hook refuses a second wire request even if an SDK handler
    attempts a redirect or retry. Never reuse this transport for general S3.
    """
    def __init__(self, account, bucket, access_key, secret_key):
        if not isinstance(account, str) or not re.fullmatch("[0-9a-f]{32}", account):
            raise ValueError("invalid-account")
        if not isinstance(bucket, str) or not re.fullmatch("[a-z0-9][a-z0-9-]{1,61}[a-z0-9]", bucket):
            raise ValueError("invalid-bucket")
        if not all(isinstance(x, str) and x for x in (access_key, secret_key)):
            raise ValueError("credentials-unavailable")
        self._account, self._bucket = account, bucket
        self._access, self._secret = access_key, secret_key

    def _client(self):
        import boto3
        from botocore.config import Config
        client = boto3.client(
            "s3", endpoint_url=f"https://{self._account}.r2.cloudflarestorage.com",
            region_name="auto", aws_access_key_id=self._access,
            aws_secret_access_key=self._secret,
            config=Config(signature_version="s3v4",
                          retries={"total_max_attempts": 1, "mode": "standard"},
                          connect_timeout=10, read_timeout=30,
                          s3={"addressing_style": "path"},
                          request_checksum_calculation="when_required",
                          response_checksum_validation="when_required"))
        sent = False

        def guard(**kwargs):
            nonlocal sent
            if sent:
                raise RuntimeError("wire-retry-denied")
            sent = True

        client.meta.events.register_first("before-send.s3", guard)
        return client

    def put_once(self, key, source, size, checksum):
        client = self._client()
        try:
            with Path(source).open("rb") as stream:
                client.put_object(Bucket=self._bucket, Key=key, Body=stream,
                                  ContentLength=size, IfNoneMatch="*",
                                  StorageClass="STANDARD",
                                  ContentType="application/octet-stream",
                                  Metadata={"ciphertext-sha256": checksum})
        finally:
            client.close()

    def get_once(self, key, destination, size):
        client = self._client()
        try:
            result = client.get_object(Bucket=self._bucket, Key=key)
            body = result["Body"]
            try:
                if result.get("ContentLength") != size:
                    raise ValueError("remote-size-mismatch")
                total = 0
                with Path(destination).open("xb") as out:
                    while block := body.read(min(1024 * 1024, size-total+1)):
                        total += len(block)
                        if total > size:
                            raise ValueError("remote-size-exceeded")
                        out.write(block)
                if total != size:
                    raise ValueError("remote-size-mismatch")
            finally:
                body.close()
        finally:
            client.close()


def transfer_pilot(source, expected_sha, reservation_id, *, transport,
                   reserve, private_standard_verified=False):
    """Return proof of ciphertext read-back and byte-identical decryption only.

    reserve must durably commit the full bytes and both operations before
    returning 'reserved'. Provider errors are intentionally redacted. The
    same reservation ID may never be replayed; ambiguous writes need separate
    reconciliation, not automatic retries. Caller handles independent restore.
    """
    if private_standard_verified is not True:
        raise ValueError("private-standard-bucket-unverified")
    src = Path(source)
    if not src.is_file() or not 0 < src.stat().st_size <= MAX_PILOT_BYTES:
        raise ValueError("pilot-byte-limit")
    if not isinstance(expected_sha, str) or not re.fullmatch("[0-9a-f]{64}", expected_sha):
        raise ValueError("source-digest-unavailable")
    if digest(src) != expected_sha:
        raise ValueError("source-digest-mismatch")
    with tempfile.TemporaryDirectory(prefix="bob-r2-pilot-") as tmp:
        root = Path(tmp)
        encrypted, downloaded, restored = (root / name for name in
                                           ("sealed", "download", "restored"))
        proof = sealing.seal(src, encrypted, expected_sha)
        size, checksum = proof["ciphertextBytes"], proof["ciphertextSha256"]
        if size > MAX_PILOT_BYTES + sealing.OVERHEAD:
            raise ValueError("pilot-byte-limit")
        if reserve(reservation_id, added_bytes=size, class_a=1, class_b=1) != "reserved":
            raise ValueError("budget-reservation-denied")
        key = "bob-pilot/v1/" + checksum
        try:
            transport.put_once(key, encrypted, size, checksum)
        except Exception:
            raise RuntimeError("r2-write-unconfirmed") from None
        try:
            transport.get_once(key, downloaded, size)
        except Exception:
            raise RuntimeError("r2-readback-unconfirmed") from None
        if downloaded.stat().st_size != size or digest(downloaded) != checksum:
            raise ValueError("ciphertext-readback-mismatch")
        sealing.unseal(downloaded, restored, expected_sha)
        if digest(restored) != expected_sha:
            raise ValueError("plaintext-readback-mismatch")
        return {"key": key, "ciphertextSha256": checksum, "ciphertextBytes": size,
                "plaintextSha256": expected_sha, "remoteDownloadVerified": True,
                "encryptionVerified": True, "restoreVerified": False,
                "deletionPermitted": False}
