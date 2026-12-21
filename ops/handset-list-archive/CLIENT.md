# Candidate admission and signed handset/recovery request contract (staging)

Dependent on explicit synced-10-row archive provenance. No network route,
Android integration, remote key setup, cloud writes, or deletion is enabled.

- The candidate selector only recognizes the distinct confirmed namespace. It
  rejects pending capture, uncertain timestamps, a second/raw representation,
  same-batch ambiguous historical file, incomplete or stale owner protection
  state, active/fallback batch, and all three latest confirmations (including
  ties). The actual device must hold its archive lifecycle lock and obtain the
  complete active/fallback set from an authenticated current source. Missing
  confirmation or data is never equivalent to permission. Legacy archives
  need a separate trusted provenance recovery workflow before selection.
- The reference preparation method seals a new ciphertext only; it cannot
  remove a local file. The Android Keystore integration must use the paired
  and pinned device signing identity; this code does not provision that key.
- The reference device request signs exact manifest bytes, path, timestamp,
  random nonce and domain. Only archive/status are available from this
  client. The response must match the expected object and manifest, contain
  a valid observed version, and have both restore and deletion flags false.
- Independent Python recovery authorization signs the exact immutable object
  version using a distinct, authorized receipt key. It rejects the device
  and decryption identities as receipt signers. A provider response must
  have the exact version, checksum, size, content type and length.
- Real HTTP adapters still require a configured private pinned HTTPS origin,
  redirect prohibition, bounded streaming, timeouts, durable request state,
  protected key custody and budget admission. A successful write must not
  trigger a recovery receipt or deletion. A successful GET is only input to
  the independent full AES-GCM/GZIP/JSON restore. Do not double-account a
  Worker-reserved R2 operation; reconcile its durable reservation.
- Before deletion a later device implementation must re-read the local exact
  bytes under its lifecycle lock, verify fresh actual restore receipt, rerun
  current candidate policy and confirm long-term recoverability/key custody.
  Neither these reference tests nor any filename establishes live acceptance.

Tests: `python -m unittest -v test_handset_list_archive_client test_handset_list_archive_recovery_request`.
The Java test exercises synthetic candidate selection and generates signed
request fields; Python verifies the exact Worker wire signature. Recovery
headers/body tests use ephemeral keys and synthetic ciphertext only.
