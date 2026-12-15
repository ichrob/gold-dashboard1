# Separate recovery service — locked, deploy only after custody/admission proof

The device can now prepare a version-bound signed POST /v1/restore-proof. The
separate service verifies the pinned device signature and signed manifest,
then authenticates both private recovery keys against their pinned public keys.
It uses only the private service binding HANDSET_ARCHIVE_TRANSPORT; that
transport authenticates a distinct receipt-key-signed /v1/recover request and
makes a new durable Class B reservation before its own exact-version GET.
The service does not accept a ciphertext/cleartext upload or reuse the writer's
memory. No public route or direct R2 binding is created here.

The recovery service verifies provider version, length, SHA-256, AES-GCM AAD/tag,
RSA-OAEP unwrapping, exact gzip bytes, complete gzip decoding and original
JSON bytes plus batch identity. The strict parser rejects duplicate keys and
does not materialize isolated large image strings. It signs a canonical
bob-handset-list-restore-v1 receipt using the distinct receipt signing key.
An existing Python proof verifier independently validates the output against
the original still-present gzip. No deletion is performed or permitted here.

Recovery intentionally refuses originals above 8 MiB or gzip above 4 MiB,
rather than risk a free Worker memory/CPU failure or unbounded decompression.
Actual archive dimensions and paid-free runtime CPU/memory must be measured
before enabling; oversized archives stay local until a bounded independently
verified restore path exists. Even smaller objects require actual live proof.

Separate protected recovery bindings (private values never in GitHub, APK,
uploader, diagnostics, logs or ChatGPT):
- HANDSET_RECOVERY_ENABLED and HANDSET_RECOVERY_ESCROW_VERIFIED, both default OFF;
- HANDSET_ARCHIVE_TRANSPORT, private service binding (not public URL);
- HANDSET_DEVICE_PUBLIC_KEY, HANDSET_ENCRYPTION_PUBLIC_KEY,
  HANDSET_RECEIPT_PUBLIC_KEY, enrolled base64 DER SPKI;
- HANDSET_RECOVERY_PRIVATE_KEY, HANDSET_RECEIPT_PRIVATE_KEY, separately protected
  base64 DER PKCS8; never add these to the upload/transport worker.

The actual protected backup of the keys must be independently available when
the handset is lost, and survive archive service/account failures. A binding
name or public-key challenge alone does not prove custody or backup. The
existing legacy Render-token recovery escrow is a different protocol; do not
reuse it or rotate it. Do not enable a route or copy secrets into an ordinary
cloud file to work around missing authorized custody. Account-wide R2/D1
budget coverage, scoped device enrollment, exact immutable archive retention,
actual separate GET and device verification remain prerequisites.

Six Node mock/crypto tests incl. Python receipt interoperability and the
Java→Python version-bound request test run without a remote provider, real
archive, production key or deletion. A successful test is not device acceptance.
