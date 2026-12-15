# Handset archive ciphertext transport — locked review stage

This module is independent of the trading/scanner runtime. It has **no deployed
route, cron, deletion method, or plaintext handling**. The Android release
continues to use local compaction; this is not evidence that a real handset
archive has been restored.

## Wire contract

All requests are POSTs, with no query parameters. Supply the exact canonical
manifest bytes and its device signature as unpadded base64url in
`X-Bob-Manifest` and `X-Bob-Manifest-Signature`. The signed request text uses
UTF-8, LF separators, no final newline:

1. `bob-handset-list-transport-v1`
2. `POST`
3. exact path (`/v1/archive`, `/v1/status`, or `/v1/recover`)
4. Unix epoch milliseconds (also `X-Bob-Request-Time`)
5. 32 lowercase hex random characters (also `X-Bob-Request-Nonce`)
6. lowercase SHA-256 of the manifest bytes
7. exact object version for recovery (also `X-Bob-Object-Version`); otherwise `-`

Sign this text with RSA PKCS#1 v1.5 SHA-256, unpadded base64url in
`X-Bob-Request-Signature`. Archive/status use the device signing key; recovery
uses the separate independent recovery signing key. Only archive has a body
(raw ciphertext, not gzip or clear JSON). Reject clock skew over 60 seconds.

The object key is content-addressed by ciphertext SHA-256 in a dedicated
namespace. Upload is conditional create-only, verifies the provider checksum,
size, class and manifest digest, then reports the provider object version.
A lost response is investigated through a separately reserved status request,
never by repeating the write. Recovery reads exactly the observed version and
must independently verify, decrypt, decompress, restore and sign the receipt as
specified in README.md. An upload/status acknowledgement never authorizes local
deletion. Treat all failures or ambiguities as no deletion.

## Admission and deployment

The existing D1 reservation ledger is called before each R2 operation.
Reservations are one-use and burned on ambiguity. Each upload reserves bytes
and one Class A request, each status/recovery one Class B request. Independently
enforce full account-wide budget coverage and fresh, conservative measurements,
including other writers. The transport additionally requires a D1 headroom
proof expiring within five minutes (not yet automatically issued). All gates
default locked. No increase to provider plans is authorized.

Bindings: `ARCHIVE` (private Standard R2), `BUDGET` (existing D1);
`HANDSET_ARCHIVE_ENABLED`, `HANDSET_KEY_CUSTODY_VERIFIED`,
`HANDSET_R2_PRIVATE_STANDARD_VERIFIED` (all must equal 1),
`HANDSET_D1_HEADROOM_UNTIL_MS`, `HANDSET_DEVICE_PUBLIC_KEY`,
`HANDSET_RECEIPT_PUBLIC_KEY` (base64 SPKI DER), and
`HANDSET_ENCRYPTION_KEY_ID` (SHA-256 of separate encryption public key SPKI).
Private keys must never be in this Worker, GitHub, diagnostics, or logs.

Before enabling: verify protected separated recovery key custody and backup;
authenticate and enroll real handset; prove exact deployed runtime semantics
and independent account-wide budget coverage; test the independent restore
with a real archive; preserve active/fallback/latest and unconfirmed lists.
A receipt must bind the exact source and archive version. Never delete on
upload alone. The current seven synthetic transport tests do not establish
any of those live production prerequisites.

Run: `node --test ops/handset-list-archive/transport.test.mjs`.
