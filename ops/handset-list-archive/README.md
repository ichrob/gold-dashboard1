# External restore gate for confirmed handset morning lists (staging)

This is an isolated interoperability and safety implementation, **not**
an enabled network path. The local app compaction in #2662 continues
independently. No cloud resource, credential, archive, Android build,
scheduled job or deletion is activated by these files.

## Protocol and independent evidence

1. Start with an older confirmed private `morning-list-confirmed-<batch>.json.gz`
   file after local compaction. The current/fallback list, newest three
   confirmed lists, pending/unconfirmed/legacy originals and individual detail
   protocols are outside this route. Historical morning-list-received names
   were also assigned for server-rejected/superseded captures and are blocked
   until independently reconciled to the exact original and a successful
   ten-row receipt. A name alone is never permission for final deletion. The reference Java implementation
   streams the original GZIP representation to recover byte count and SHA-256
   of the exact JSON, including all captured images, local recognition and
   metadata. It separately fingerprints the gzip bytes.
2. Use a random 256-bit AES key and random 96-bit GCM nonce for each archive.
   Wrap the AES key with a pinned RSA recovery public key (RSA-OAEP,
   SHA-256/MGF1-SHA256); only the independent protected recovery environment
   holds the corresponding private key. AES-GCM authenticates the fixed-order
   header as AAD. The device signs the final canonical manifest with its
   separately authorized, paired identity (RSA PKCS#1 v1.5 SHA-256). The
   manifest includes the batch, exact raw/gzip digests and lengths, key
   fingerprints, IV, wrapped key, ciphertext digest and length.
3. The uploader authenticates the manifest and checks the ciphertext.
   It is not allowed to decrypt or sign a recovery receipt. With a
   separately established private Standard R2 route and a durable
   **account-wide** budget reservation, the uploader writes a
   content-addressed object using an atomic create-only condition.
   The provider-returned unique object version is required. A write
   acknowledgement is never a restore proof.
4. The separate recovery environment authenticates the original device
   manifest, reserves a separate provider read, fetches the exact
   immutable object and checks observed version, digest and length.
   It unwraps the AES key via its protected private key, verifies GCM,
   checks the exact gzip digest/length, decompresses through EOF/CRC and
   checks **original JSON bytes**, length, and batch identity. The recovery
   environment signs a receipt binding all these fields and the provider
   object version, using a different pinned receipt-signing key.
5. The reference Java verifier checks the signed receipt, exact expected
   object version and a ten-minute freshness window against the still-local
   exact gzip and original decoded bytes. It never deletes a file.
   Real local deletion still requires the separate device retention lock,
   archived-file identity recheck, current/fallback protection, an
   operational recovery/retention policy and actual production acceptance.

Wire values: fixed-order ASCII newline-separated fields, no trailing newline,
canonical decimal integer lengths and millisecond timestamp, lowercase SHA-256
hex, canonical unpadded URL-safe Base64 binary values. Python field lists and
Java field lists are tested against one another. The GCM authentication tag
is the final 16 bytes of the ciphertext. Object version is the observed
provider-generated version; do not substitute a user timestamp or a successful
upload response. R2 must never permit overwrite or delete in this namespace
while receipts are actionable.

## Required before production

- Use the existing private Standard R2 bucket only with current verified
  account-wide coverage/delayed-use reconciliation and durable reservations
  (see `r2_archive_admission.py`, `r2_budget_ledger.py` and the isolated
  `ops/r2-budget` candidate). A current storage-volume reading alone cannot
  prove that all operation and storage caps will stay below free limits.
- Provision the encryption public/private pair and a separate receipt key
  with independently verified recovery custody and key backup. Do not
  expose a recovery private key to the handset, uploader, repository,
  logs or ChatGPT. Pin authorized public key fingerprints; never accept
  arbitrary request-supplied verification keys.
- Implement authenticated scoped HTTPS transport in the existing
  Cloudflare ecosystem without Render or Termux. Required adapter methods:
  create-only R2 put with provider checksum/version; separate R2 GET
  returning observed version and exact ciphertext; durable accounting of
  successful, failed and ambiguous provider operations.
- Test one real older confirmed list end-to-end without removing either local
  archive representation. Recheck actual object recovery and signed
  receipt on the real installed Samsung. Only after this and independent
  key custody/budget acceptance enable bounded automatic cleanup.
- If any evidence or permission is missing, keep the local gzip archive.
  Do not use the normal successful morning-list import receipt as proof.

## Tests

`python -m unittest -v test_handset_list_archive_proof test_handset_list_archive_interop`

The latter compiles pure Java reference sources with the available JDK,
uses ephemeral test-only RSA keys, encrypts synthetic JSON on Java, restores
with Python via separate mock object store read, and verifies the signed
receipt again in Java. No real archive, provider transaction or production
key is used. Tests do not claim the handset APK or R2 route are deployed.
