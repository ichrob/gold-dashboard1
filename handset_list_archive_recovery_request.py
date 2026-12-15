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


def catalog_headers(ciphertext_sha256, *, receipt_private, receipt_key_id, device_public,
                    encryption_key_id, expected_version=None, now_ms=None):
    """Authorize one independent metadata lookup, without a handset or manifest.

    Use a ciphertext digest from an authorized private bucket listing/inventory.
    Never derive a trust pin from the object metadata itself.
    """
    if (not proof._hex(ciphertext_sha256) or not proof._hex(encryption_key_id)
            or proof.pubid(receipt_private) != receipt_key_id
            or len({receipt_key_id, proof.pubid(device_public), encryption_key_id}) != 3
            or (expected_version is not None and
                (not isinstance(expected_version, str) or not proof.OBJECT_VERSION.fullmatch(expected_version)))):
        raise ValueError("catalog-request-identity")
    stamp = int(time.time()*1000) if now_ms is None else now_ms
    if type(stamp) is not int or not 1 <= stamp <= 100_000_000_000_000:
        raise ValueError("catalog-request-clock")
    nonce = secrets.token_hex(16)
    canonical = "\n".join((DOMAIN, "POST", "/v1/catalog", str(stamp), nonce,
                           ciphertext_sha256, expected_version or "-")).encode("ascii")
    headers = {"X-Bob-Ciphertext-Sha256": ciphertext_sha256,
               "X-Bob-Request-Time": str(stamp), "X-Bob-Request-Nonce": nonce,
               "X-Bob-Request-Signature": proof._sign(receipt_private, canonical)}
    if expected_version is not None:
        headers["X-Bob-Object-Version"] = expected_version
    return headers


def checked_catalog(ciphertext_sha256, status, response, *, device_public,
                    encryption_key_id, expected_version=None):
    """Reconstitute the exact independently stored manifest, not an assertion
    from the original uploader. Verify the previously enrolled device pin.
    The result is input to a separate GET/restore, never a deletion receipt.
    """
    if (status != 200 or not proof._hex(ciphertext_sha256) or not isinstance(response, dict)
            or set(response) != {"manifest", "manifestSignature", "manifestSha256",
                                  "objectKey", "objectVersion", "externalRestoreVerified", "deletionPermitted"}
            or response["externalRestoreVerified"] is not False or response["deletionPermitted"] is not False):
        raise ValueError("unconfirmed-catalog-response")
    raw = proof._dec(response["manifest"],4096)
    values = raw.decode("ascii").split("\n")
    if len(values) != len(proof.MANIFEST_FIELDS):
        raise ValueError("catalog-manifest-fields")
    manifest = dict(zip(proof.MANIFEST_FIELDS,values))
    for field in ("sourceBytes","gzipBytes","ciphertextBytes"):
        v=manifest[field]
        if not v.isascii() or not v.isdecimal() or len(v)>16:
            raise ValueError("catalog-manifest-length")
        manifest[field]=int(v)
    if proof.manifest_bytes(manifest) != raw:
        raise ValueError("catalog-noncanonical-manifest")
    mh=proof.verify_device_manifest(manifest,response["manifestSignature"],device_public,encryption_key_id)
    version=response["objectVersion"]
    if (response["manifestSha256"] != mh or manifest["ciphertextSha256"] != ciphertext_sha256
            or response["objectKey"] != proof.PREFIX+ciphertext_sha256
            or not isinstance(version,str) or not proof.OBJECT_VERSION.fullmatch(version)
            or (expected_version is not None and expected_version != version)):
        raise ValueError("catalog-object-binding")
    return manifest,response["manifestSignature"],{
        "manifestSha256":mh,"objectKey":response["objectKey"],"objectVersion":version,
        "externalRestoreVerified":False,"deletionPermitted":False}
