"""Dedicated versioned R2 archive encryption, independent of the Push token.

Explicit 256-bit keys only. No key generation or provisioning in production,
no network calls at import, no fallback to Drive keys. Callers must keep an
independent protected recovery keyring including retired keys. This module
does not authorize source deletion or a live database restore.
"""
import hashlib
import os
import re
import tempfile
from pathlib import Path

from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes
from r2_archive_admission import MAX_PILOT_BYTES

MAGIC = b"BOBR2K01"
KEY_ID_BYTES = 16
NONCE_BYTES = 12
TAG_BYTES = 16
HEADER_BYTES = len(MAGIC) + KEY_ID_BYTES + NONCE_BYTES
OVERHEAD = HEADER_BYTES + TAG_BYTES
CHUNK = 1024 * 1024


def key_id(key):
    if type(key) is not bytes or len(key) != 32:
        raise ValueError("r2-archive-key-unavailable")
    return hashlib.sha256(b"bob-r2-key-id-v1\x00" + key).digest()[:KEY_ID_BYTES].hex()


def _check_digest(value):
    if not isinstance(value, str) or not re.fullmatch("[0-9a-f]{64}", value):
        raise ValueError("digest-unavailable")


def _new_temp(destination):
    destination = Path(destination)
    if destination.exists() or destination.is_symlink():
        raise FileExistsError("archive-destination-exists")
    return tempfile.NamedTemporaryFile(mode="wb", prefix=".bob-r2-", dir=destination.parent,
                                       delete=False)


def seal(source, destination, expected_sha256, *, key):
    """Stream, authenticate version/key ID, publish without replacing a file."""
    _check_digest(expected_sha256)
    ident = key_id(key)
    source, destination = Path(source), Path(destination)
    size = source.stat().st_size
    if not 0 < size <= MAX_PILOT_BYTES:
        raise ValueError("archive-size-limit")
    nonce = os.urandom(NONCE_BYTES)
    header = MAGIC + bytes.fromhex(ident) + nonce
    enc = Cipher(algorithms.AES(key), modes.GCM(nonce)).encryptor()
    enc.authenticate_additional_data(header)
    plain_hash, encrypted_hash = hashlib.sha256(), hashlib.sha256()
    temp = _new_temp(destination)
    try:
        with temp as dst, source.open("rb") as src:
            dst.write(header)
            encrypted_hash.update(header)
            copied = 0
            while block := src.read(CHUNK):
                copied += len(block)
                if copied > size:
                    raise ValueError("source-changed")
                plain_hash.update(block)
                piece = enc.update(block)
                dst.write(piece)
                encrypted_hash.update(piece)
            final = enc.finalize() + enc.tag
            dst.write(final)
            encrypted_hash.update(final)
            if copied != size or plain_hash.hexdigest() != expected_sha256:
                raise ValueError("source-changed")
            dst.flush()
            os.fsync(dst.fileno())
        os.link(temp.name, destination)
    finally:
        Path(temp.name).unlink(missing_ok=True)
    return {"format":"r2-aes256-gcm-keyed-v1", "keyId":ident,
            "plaintextSha256":expected_sha256,
            "ciphertextSha256":encrypted_hash.hexdigest(),
            "ciphertextBytes":size+OVERHEAD}


def unseal(source, destination, expected_sha256, *, lookup_key):
    """Restore only with the exact key ID and valid authenticated ciphertext."""
    _check_digest(expected_sha256)
    source, destination = Path(source), Path(destination)
    size = source.stat().st_size
    if not OVERHEAD < size <= MAX_PILOT_BYTES + OVERHEAD:
        raise ValueError("archive-size-limit")
    with source.open("rb") as src:
        header = src.read(HEADER_BYTES)
        if len(header)!=HEADER_BYTES or not header.startswith(MAGIC):
            raise ValueError("archive-format-invalid")
        ident = header[len(MAGIC):len(MAGIC)+KEY_ID_BYTES].hex()
        try:
            key = lookup_key(ident)
            if key_id(key)!=ident:
                raise ValueError("wrong-key")
        except Exception:
            raise ValueError("archive-key-unavailable") from None
        src.seek(-TAG_BYTES, os.SEEK_END)
        tag = src.read(TAG_BYTES)
        src.seek(HEADER_BYTES)
        dec = Cipher(algorithms.AES(key), modes.GCM(header[-NONCE_BYTES:],tag)).decryptor()
        dec.authenticate_additional_data(header)
        temp = _new_temp(destination)
        try:
            plain_hash = hashlib.sha256()
            with temp as dst:
                remaining = size-OVERHEAD
                while remaining:
                    block = src.read(min(CHUNK,remaining))
                    if not block:
                        raise ValueError("archive-truncated")
                    remaining -= len(block)
                    piece = dec.update(block)
                    dst.write(piece)
                    plain_hash.update(piece)
                final = dec.finalize()
                dst.write(final)
                plain_hash.update(final)
                if plain_hash.hexdigest()!=expected_sha256:
                    raise ValueError("archive-digest-mismatch")
                dst.flush()
                os.fsync(dst.fileno())
            os.link(temp.name,destination)
        finally:
            Path(temp.name).unlink(missing_ok=True)
    return {"keyId":ident,"plaintextSha256":expected_sha256,
            "encryptionVerified":True,"deletionPermitted":False}
