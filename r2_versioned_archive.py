"""Isolated versioned R2 archive writer and separate recovery path.

No default credentials, deployment, scheduling or deletion. Every remote
operation requires a durable account-wide reservation. The transfer proof
is not an independent database restore. Production key escrow and an
independent restore environment must be established separately.
"""
import re
import tempfile
from pathlib import Path

import r2_archive_keyring as crypt
from r2_archive_transfer import digest
from r2_archive_admission import MAX_PILOT_BYTES

PREFIX = "bob-archive/v2/"


def _hex(value, length):
    return isinstance(value, str) and bool(re.fullmatch("[0-9a-f]{%d}" % length,value))


def upload(source, expected_sha, reservation_id, *, transport, reserve,
           archive_key, private_standard_verified=False,
           independent_key_backup_verified=False):
    if private_standard_verified is not True or independent_key_backup_verified is not True:
        raise ValueError("archive-prerequisites-unverified")
    with tempfile.TemporaryDirectory(prefix="bob-r2-write-") as tmp:
        sealed=Path(tmp)/"sealed"
        downloaded=Path(tmp)/"download"
        restored=Path(tmp)/"restored"
        proof=crypt.seal(source,sealed,expected_sha,key=archive_key)
        size=proof["ciphertextBytes"]
        checksum=proof["ciphertextSha256"]
        key=PREFIX+checksum
        if reserve(reservation_id,added_bytes=size,class_a=1,class_b=1)!="reserved":
            raise ValueError("budget-reservation-denied")
        try:
            transport.put_once(key,sealed,size,checksum)
            transport.get_once(key,downloaded,size)
        except Exception:
            raise RuntimeError("archive-transfer-unconfirmed") from None
        if downloaded.stat().st_size!=size or digest(downloaded)!=checksum:
            raise ValueError("ciphertext-readback-mismatch")
        crypt.unseal(downloaded,restored,expected_sha,lookup_key=lambda _:archive_key)
        if digest(restored)!=expected_sha:
            raise ValueError("plaintext-readback-mismatch")
    return {**proof,"key":key,"remoteDownloadVerified":True,
            "independentRestoreVerified":False,"deletionPermitted":False}


def recover(proof, destination, reservation_id, *, read_transport, reserve,
            recovery_key_lookup, private_standard_verified=False):
    """Independent caller supplies separate read credentials and keyring.

    Caller must authenticate the original manifest separately; this checks
    byte integrity, not the provenance or authorization of the manifest.
    No existing destination may be overwritten.
    """
    if private_standard_verified is not True:
        raise ValueError("private-standard-bucket-unverified")
    if not isinstance(proof,dict):
        raise ValueError("archive-proof-invalid")
    size=proof.get("ciphertextBytes")
    checksum=proof.get("ciphertextSha256")
    expected=proof.get("plaintextSha256")
    ident=proof.get("keyId")
    if (proof.get("format")!="r2-aes256-gcm-keyed-v1"
            or not _hex(checksum,64) or not _hex(expected,64) or not _hex(ident,32)
            or proof.get("key")!=PREFIX+checksum
            or type(size) is not int or not crypt.OVERHEAD<size<=MAX_PILOT_BYTES+crypt.OVERHEAD):
        raise ValueError("archive-proof-invalid")
    destination=Path(destination)
    if destination.exists() or destination.is_symlink():
        raise FileExistsError("archive-destination-exists")
    # Resolve and validate the key before spending a read operation.
    try:
        recovery_key=recovery_key_lookup(ident)
        if crypt.key_id(recovery_key)!=ident:
            raise ValueError("wrong-key")
    except Exception:
        raise ValueError("recovery-key-unavailable") from None
    if reserve(reservation_id,added_bytes=0,class_a=0,class_b=1)!="reserved":
        raise ValueError("budget-reservation-denied")
    with tempfile.TemporaryDirectory(prefix="bob-r2-recovery-") as tmp:
        downloaded=Path(tmp)/"download"
        try:
            read_transport.get_once(proof["key"],downloaded,size)
        except Exception:
            raise RuntimeError("archive-recovery-download-unconfirmed") from None
        if downloaded.stat().st_size!=size or digest(downloaded)!=checksum:
            raise ValueError("ciphertext-readback-mismatch")
        def lookup(actual):
            if actual!=ident:
                raise ValueError("key-id-mismatch")
            return recovery_key
        result=crypt.unseal(downloaded,destination,expected,lookup_key=lookup)
    return {**result,"remoteDownloadVerified":True,"byteRecoveryVerified":True,
            "databaseRestoreVerified":False,"deletionPermitted":False}
