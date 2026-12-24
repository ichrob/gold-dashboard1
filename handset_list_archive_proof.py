"""Exact handset-list archive protocol. No credentials, scheduler, network or deletion.

The phone signs a manifest binding original JSON, gzip representation and
ciphertext. A writer may store ciphertext only; a distinct recovery process
with the protected RSA private key retrieves the exact immutable R2 version,
checks both representations and signs a short-lived receipt. All transports
and account-wide reservations are injected. No flag here deletes a file.
"""
import base64
import gzip
import hashlib
import io
import json
import re
import time
from dataclasses import dataclass

from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import padding, rsa
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
import os

VERSION = "bob-handset-list-archive-v1"
RECEIPT = "bob-handset-list-restore-v1"
PREFIX = "bob-handset-list/v1/"
MAX_RAW = 64 * 1024 * 1024
MAX_GZIP = 16 * 1024 * 1024 - 16
MAX_CIPHER = MAX_GZIP + 16
RECEIPT_MAX_AGE_MS = 10 * 60 * 1000
HEX = re.compile(r"[0-9a-f]{64}\Z")
BATCH = re.compile(r"[0-9a-f]{32}\Z")
OBJECT_VERSION = re.compile(r"[A-Za-z0-9_-]{1,128}\Z")
B64 = re.compile(r"[A-Za-z0-9_-]+\Z")
HEADER_FIELDS = ("version", "batchId", "sourceSha256", "sourceBytes",
                 "gzipSha256", "gzipBytes", "encryptionKeyId", "iv", "wrappedKey")
MANIFEST_FIELDS = HEADER_FIELDS + ("ciphertextSha256", "ciphertextBytes", "deviceKeyId")
RECEIPT_FIELDS = ("version", "manifestSha256", "objectKey", "objectVersion",
                  "sourceSha256", "sourceBytes", "gzipSha256", "gzipBytes",
                  "ciphertextSha256", "ciphertextBytes", "encryptionKeyId",
                  "restoreAtMs", "receiptKeyId")


def digest(data):
    return hashlib.sha256(data).hexdigest()


def pubid(key):
    if isinstance(key, rsa.RSAPrivateKey):
        key = key.public_key()
    if not isinstance(key, rsa.RSAPublicKey) or key.key_size < 2048:
        raise ValueError("invalid-pinned-rsa-key")
    return digest(key.public_bytes(serialization.Encoding.DER,
                                   serialization.PublicFormat.SubjectPublicKeyInfo))


def _enc(data):
    return base64.urlsafe_b64encode(data).decode("ascii").rstrip("=")


def _dec(text, max_bytes):
    if not isinstance(text, str) or len(text) > 2 * max_bytes or not B64.fullmatch(text):
        raise ValueError("invalid-base64url")
    result = base64.urlsafe_b64decode(text + "=" * (-len(text) % 4))
    if len(result) > max_bytes or _enc(result) != text:
        raise ValueError("invalid-base64url")
    return result


def _hex(text):
    return isinstance(text, str) and HEX.fullmatch(text)


def _integer(value, lo, hi):
    return type(value) is int and lo <= value <= hi


def _lines(value, fields):
    # ASCII, fixed order, no trailing newline. Every string is validated first.
    return "\n".join(str(value[f]) for f in fields).encode("ascii")


def _sign(private, payload):
    if not isinstance(private, rsa.RSAPrivateKey):
        raise ValueError("signer-unavailable")
    pubid(private)
    return _enc(private.sign(payload, padding.PKCS1v15(), hashes.SHA256()))


def _verify(public, signature, payload):
    pubid(public)
    try:
        public.verify(_dec(signature, 1024), payload, padding.PKCS1v15(), hashes.SHA256())
    except Exception as exc:
        raise ValueError("invalid-signature") from exc


def _validate_manifest(m):
    if not isinstance(m, dict) or set(m) != set(MANIFEST_FIELDS):
        raise ValueError("manifest-fields")
    if (m["version"] != VERSION or not isinstance(m["batchId"], str)
            or not BATCH.fullmatch(m["batchId"]) or any(not _hex(m[k]) for k in (
              "sourceSha256", "gzipSha256", "encryptionKeyId",
              "ciphertextSha256", "deviceKeyId"))):
        raise ValueError("manifest-identity")
    if (not _integer(m["sourceBytes"], 1, MAX_RAW)
            or not _integer(m["gzipBytes"], 1, MAX_GZIP)
            or not _integer(m["ciphertextBytes"], 17, MAX_CIPHER)
            or m["ciphertextBytes"] != m["gzipBytes"] + 16
            or len(_dec(m["iv"], 12)) != 12
            or not 256 <= len(_dec(m["wrappedKey"], 1024)) <= 1024):
        raise ValueError("manifest-length")


def manifest_bytes(m):
    _validate_manifest(m)
    return _lines(m, MANIFEST_FIELDS)


def _check_source(zipped, raw_size, raw_sha, batch):
    """Streaming bounded GZIP restore through EOF/CRC. Never publish plaintext."""
    if not isinstance(zipped, bytes) or not 0 < len(zipped) <= MAX_GZIP:
        raise ValueError("gzip-size")
    h = hashlib.sha256()
    current = 0
    # The original JSON is exact evidence, not a regenerated row list.
    # Parse only the batch identity after the bounded restore, so a different
    # batch cannot receive an otherwise well-formed receipt.
    data = io.BytesIO()
    with gzip.GzipFile(fileobj=io.BytesIO(zipped), mode="rb") as stream:
        while True:
            piece = stream.read(65536)
            if not piece:
                break
            current += len(piece)
            if current > raw_size or current > MAX_RAW:
                raise ValueError("gzip-restore-over-limit")
            h.update(piece)
            data.write(piece)
    if current != raw_size or h.hexdigest() != raw_sha:
        raise ValueError("original-bytes-mismatch")
    # Reject repeated keys, including repeated batchId. No parsing-derived
    # reconstruction is used for the hash or byte count.
    def unique_pairs(pairs):
        out = {}
        for k, v in pairs:
            if k in out:
                raise ValueError("original-json-duplicate-field")
            out[k] = v
        return out
    parsed = json.loads(data.getvalue(), object_pairs_hook=unique_pairs)
    if not isinstance(parsed, dict) or parsed.get("batchId") != batch:
        raise ValueError("original-batch-mismatch")


def seal(zipped, raw_sha, raw_size, batch_id, encryption_public, device_private):
    """Synthetic/reference phone-side implementation; no private recovery key."""
    if (not _hex(raw_sha) or not _integer(raw_size, 1, MAX_RAW)
            or not isinstance(batch_id, str) or not BATCH.fullmatch(batch_id)):
        raise ValueError("invalid-source-identity")
    _check_source(zipped, raw_size, raw_sha, batch_id)
    key, iv = os.urandom(32), os.urandom(12)
    wrapped = encryption_public.encrypt(key, padding.OAEP(
        mgf=padding.MGF1(hashes.SHA256()), algorithm=hashes.SHA256(), label=None))
    m = dict(version=VERSION, batchId=batch_id, sourceSha256=raw_sha,
             sourceBytes=raw_size, gzipSha256=digest(zipped), gzipBytes=len(zipped),
             encryptionKeyId=pubid(encryption_public), iv=_enc(iv), wrappedKey=_enc(wrapped))
    ciphertext = AESGCM(key).encrypt(iv, zipped, _lines(m, HEADER_FIELDS))
    m.update(ciphertextSha256=digest(ciphertext), ciphertextBytes=len(ciphertext),
             deviceKeyId=pubid(device_private))
    return m, _sign(device_private, manifest_bytes(m)), ciphertext


def verify_device_manifest(m, signature, device_public, encryption_key_id):
    payload = manifest_bytes(m)
    if m["deviceKeyId"] != pubid(device_public) or m["encryptionKeyId"] != encryption_key_id:
        raise ValueError("unpaired-key")
    _verify(device_public, signature, payload)
    return digest(payload)


@dataclass(frozen=True)
class Admission:
    private_standard_verified: bool
    independent_key_custody_verified: bool
    immutable_object_version_verified: bool

    def check(self):
        if (self.private_standard_verified is not True
                or self.independent_key_custody_verified is not True
                or self.immutable_object_version_verified is not True):
            raise ValueError("archive-prerequisites-unverified")


def upload(m, signature, ciphertext, *, device_public, encryption_key_id,
           admission, reservation_id, reserve, put_once):
    """Upload only signed ciphertext, after a durable account-wide reservation.

    put_once is required to refuse overwrite, return the exact provider object
    version and verify the supplied ciphertext checksum. No recovery key here.
    An ambiguous response burns its reservation; caller must reconcile first.
    """
    if type(admission) is not Admission:
        raise ValueError("archive-prerequisites-unverified")
    admission.check()
    mh = verify_device_manifest(m, signature, device_public, encryption_key_id)
    if (not isinstance(ciphertext, bytes) or len(ciphertext) != m["ciphertextBytes"]
            or digest(ciphertext) != m["ciphertextSha256"]):
        raise ValueError("ciphertext-binding")
    if reserve(reservation_id, added_bytes=len(ciphertext), class_a=1, class_b=0) != "reserved":
        raise ValueError("budget-reservation-denied")
    key = PREFIX + m["ciphertextSha256"]
    version = put_once(key, ciphertext, m["ciphertextSha256"])
    if not isinstance(version, str) or not OBJECT_VERSION.fullmatch(version):
        raise ValueError("write-version-unconfirmed")
    return {"manifestSha256": mh, "objectKey": key, "objectVersion": version,
            "externalRestoreVerified": False, "deletionPermitted": False}


def _validate_receipt(r):
    if not isinstance(r, dict) or set(r) != set(RECEIPT_FIELDS):
        raise ValueError("receipt-fields")
    if (r["version"] != RECEIPT or any(not _hex(r[k]) for k in (
        "manifestSha256", "sourceSha256", "gzipSha256", "ciphertextSha256",
        "encryptionKeyId", "receiptKeyId"))
        or r["objectKey"] != PREFIX + r["ciphertextSha256"]
        or not isinstance(r["objectVersion"], str) or not OBJECT_VERSION.fullmatch(r["objectVersion"])
        or not _integer(r["sourceBytes"], 1, MAX_RAW)
        or not _integer(r["gzipBytes"], 1, MAX_GZIP)
        or r["ciphertextBytes"] != r["gzipBytes"] + 16
        or type(r["ciphertextBytes"]) is not int
        or not _integer(r["restoreAtMs"], 1, 10**14)):
        raise ValueError("receipt-identity")


def receipt_bytes(r):
    _validate_receipt(r)
    return _lines(r, RECEIPT_FIELDS)


def restore(m, signature, upload_receipt, *, device_public, recovery_private,
            receipt_private, admission, reservation_id, reserve, get_version,
            now_ms=None):
    """Run in the separate protected recovery environment, not the writer.

    get_version must perform a separate provider GET and return the observed
    object version and ciphertext (never use writer memory/reused upload body).
    """
    if type(admission) is not Admission:
        raise ValueError("archive-prerequisites-unverified")
    admission.check()
    if pubid(recovery_private) in (pubid(device_public), pubid(receipt_private)) or pubid(receipt_private) == pubid(device_public):
        raise ValueError("recovery-keys-not-separated")
    mh = verify_device_manifest(m, signature, device_public, pubid(recovery_private))
    if not isinstance(upload_receipt, dict):
        raise ValueError("upload-receipt")
    key, version = PREFIX + m["ciphertextSha256"], upload_receipt.get("objectVersion")
    if (upload_receipt.get("manifestSha256") != mh or upload_receipt.get("objectKey") != key
            or not isinstance(version, str) or not OBJECT_VERSION.fullmatch(version)):
        raise ValueError("upload-binding")
    if reserve(reservation_id, added_bytes=0, class_a=0, class_b=1) != "reserved":
        raise ValueError("budget-reservation-denied")
    observed_version, ciphertext = get_version(key, version, m["ciphertextBytes"])
    if (observed_version != version or not isinstance(ciphertext, bytes)
            or len(ciphertext) != m["ciphertextBytes"]
            or digest(ciphertext) != m["ciphertextSha256"]):
        raise ValueError("remote-version-or-ciphertext-mismatch")
    key_material = recovery_private.decrypt(_dec(m["wrappedKey"], 1024), padding.OAEP(
        mgf=padding.MGF1(hashes.SHA256()), algorithm=hashes.SHA256(), label=None))
    if len(key_material) != 32:
        raise ValueError("aes-key-size")
    zipped = AESGCM(key_material).decrypt(_dec(m["iv"], 12), ciphertext, _lines(m, HEADER_FIELDS))
    if len(zipped) != m["gzipBytes"] or digest(zipped) != m["gzipSha256"]:
        raise ValueError("gzip-restore-mismatch")
    _check_source(zipped, m["sourceBytes"], m["sourceSha256"], m["batchId"])
    receipt = dict(version=RECEIPT, manifestSha256=mh, objectKey=key, objectVersion=version,
                   **{k:m[k] for k in ("sourceSha256","sourceBytes","gzipSha256","gzipBytes",
                                        "ciphertextSha256","ciphertextBytes","encryptionKeyId")},
                   restoreAtMs=int(time.time()*1000) if now_ms is None else now_ms,
                   receiptKeyId=pubid(receipt_private))
    return receipt, _sign(receipt_private, receipt_bytes(receipt))


def verify_receipt(m, receipt, signature, *, receipt_public, expected_version,
                   local_gzip, now_ms):
    """Validate precise restore evidence against the STILL-present local copy.

    This is a proof check only. A separate device retention policy must protect
    the newest three, active/fallback list, unconfirmed data, and recheck the
    exact file/version under the deletion lock. No file is deleted here.
    """
    mh = digest(manifest_bytes(m))
    payload = receipt_bytes(receipt)
    if (receipt["receiptKeyId"] != pubid(receipt_public)
            or pubid(receipt_public) in (m["deviceKeyId"], m["encryptionKeyId"])):
        raise ValueError("untrusted-receipt-key")
    _verify(receipt_public, signature, payload)
    if (receipt["manifestSha256"] != mh
            or receipt["objectVersion"] != expected_version
            or any(receipt[k] != m[k] for k in ("sourceSha256","sourceBytes","gzipSha256",
                   "gzipBytes","ciphertextSha256","ciphertextBytes","encryptionKeyId"))
            or not _integer(now_ms, receipt["restoreAtMs"], receipt["restoreAtMs"] + RECEIPT_MAX_AGE_MS)):
        raise ValueError("receipt-version-or-freshness-mismatch")
    if (not isinstance(local_gzip,bytes) or len(local_gzip)!=m["gzipBytes"]
            or digest(local_gzip)!=m["gzipSha256"]):
        raise ValueError("local-copy-changed")
    _check_source(local_gzip,m["sourceBytes"],m["sourceSha256"],m["batchId"])
    return {"externalRestoreVerified":True, "exactLocalCopyVerified":True, "deletionPermitted":False}
