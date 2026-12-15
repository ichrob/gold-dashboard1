"""Isolated recovery request contract. No network, credentials, or deletion.

Run only in a separately authorized recovery environment; the receipt
signer is distinct from the device signing key and decryption key.
A Worker success is not a verified restore.
"""
import secrets
import time
import handset_list_archive_proof as proof

DOMAIN = "bob-handset-list-transport-v1"


def recovery_headers(manifest, manifest_signature, version, *, device_public,
                     encryption_key_id, receipt_private, receipt_key_id, now_ms=None):
    proof.verify_device_manifest(manifest, manifest_signature, device_public, encryption_key_id)
    if (not isinstance(version, str) or not proof.OBJECT_VERSION.fullmatch(version)
            or proof.pubid(receipt_private) != receipt_key_id
            or receipt_key_id in (manifest["deviceKeyId"], manifest["encryptionKeyId"])):
        raise ValueError("recovery-request-identity")
    stamp = int(time.time()*1000) if now_ms is None else now_ms
    if type(stamp) is not int or not 1 <= stamp <= 100_000_000_000_000:
        raise ValueError("recovery-request-clock")
    nonce = secrets.token_hex(16)
    raw = proof.manifest_bytes(manifest)
    canonical = "\n".join((DOMAIN, "POST", "/v1/recover", str(stamp), nonce,
                           proof.digest(raw), version)).encode("utf-8")
    return {
        "X-Bob-Manifest": proof._enc(raw),
        "X-Bob-Manifest-Signature": manifest_signature,
        "X-Bob-Request-Time": str(stamp),
        "X-Bob-Request-Nonce": nonce,
        "X-Bob-Object-Version": version,
        "X-Bob-Request-Signature": proof._sign(receipt_private, canonical),
    }


def checked_ciphertext(manifest, expected_version, status, headers, data):
    """Treat only a bounded, exact provider response as input to independent restore.

    A real HTTPS adapter must disable redirects and enforce the configured
    private origin and body length before buffering. This function does not
    authorize deletion, issue a receipt, or perform network I/O.
    """
    proof.manifest_bytes(manifest)
    if (not isinstance(expected_version,str) or not proof.OBJECT_VERSION.fullmatch(expected_version)
            or status != 200 or not isinstance(data, bytes)):
        raise ValueError("unconfirmed-recovery-response")
    folded={}
    for name, value in headers.items():
        normalized=name.lower()
        if normalized in folded:
            raise ValueError("ambiguous-recovery-response")
        folded[normalized]=value
    if (folded.get("x-bob-object-version") != expected_version
            or folded.get("x-bob-ciphertext-sha256") != manifest["ciphertextSha256"]
            or folded.get("content-type") != "application/octet-stream"
            or folded.get("content-length") != str(manifest["ciphertextBytes"])
            or len(data) != manifest["ciphertextBytes"]
            or proof.digest(data) != manifest["ciphertextSha256"]):
        raise ValueError("recovery-ciphertext-mismatch")
    return expected_version, data
