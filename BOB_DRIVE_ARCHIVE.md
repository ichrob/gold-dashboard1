# Private evidence archive

Implementation includes an internal worker. Production activation requires
Bob-specific Google OAuth access and a separately provisioned restore server.
The automatic worker never restores into the production database instance. A ChatGPT connector login does not supply runtime credentials.
No production archive is implied by successful synthetic tests.

## Existing worker, separate restore server

`archive_worker` runs inside the existing push service. The source DATABASE_URL
is used only for read-only snapshot export. BOB_ARCHIVE_RESTORE_DATABASE_URL must
point to a different server and a differently named database. Before export,
read-only probes reject equal configured hosts or equal observed server addresses,
including aliases. No credentials or addresses appear in the receipt.

Restoration still creates only session temporary tables, one table at a time,
and rolls back afterwards. These use the separate test server's disk and compute.
PostgreSQL major versions must match. A missing restore connection blocks the
worker before claiming an archive day. No automatic paid provisioning exists.

`drive_evidence_archive.py` verifies that the configured folder is private/writable
and that Drive has known space plus a 256 MiB reserve. It exports, restores locally,
uploads without replacing files, checks uploaded metadata/SHA-256, downloads the
actual remote file, and restores that download again. Only then does it upload a
success receipt. Failure yields no success receipt. Retrying manually may leave
orphan/duplicate Drive copies; never delete those or source records automatically.

Every receipt has `deletionPermitted=false`. No source purge, retention change,
order, email, risk-rule change or paid scaling exists. After a successful remote
restore AND receipt upload, only redundant local ZIP scratch copies are removed.
Failed work remains for diagnosis; disk exhaustion blocks further work safely.
ZIP compression is lossless, not encryption; the Drive folder must remain private.

## Secure activation

Install requirements-archive.txt (included by requirements-push.txt). Configure on
the existing push service through secure environment settings:

- BOB_ARCHIVE_DRIVE_FOLDER_ID: existing private folder (never commit its identity).
- BOB_ARCHIVE_GOOGLE_AUTHORIZED_USER_JSON: Google authorized-user JSON including
  refresh token from a separately authorized OAuth client; never put it in chat,
  logs or GitHub. Prefer access scoped to the selected files/folder.
- BOB_ARCHIVE_RESTORE_DATABASE_URL: secure internal URL of the separate test server.
- BOB_ARCHIVE_ENABLED=1 only after target isolation, capacity and credentials are verified.
- BOB_ARCHIVE_WORK_DIRECTORY optionally selects scratch storage (default /tmp/bob-archive).

For encrypted owner consent, set BOB_ARCHIVE_CREDENTIAL_SOURCE=encrypted-store
and BOB_ARCHIVE_PARENT_FOLDER_ID instead of supplying a separate Google JSON.
BOB_ARCHIVE_PREPARE=1 with BOB_ARCHIVE_ENABLED=0 prepares one empty private
app-owned folder using a preallocated persisted ID. Move it through the owner's
Drive connection into the configured private archive parent; Bob verifies the
exact parent and private writable status. Preparation does not export data.

A free Render Postgres instance can support an initial isolated test, but expires
after 30 days. It is not a permanent free restore service. An unavailable test
server fails closed; never silently fall back to production or upgrade the plan.
Google OAuth in Testing also requires review before claiming durable authorization.

The existing 30-minute database samples continue. Following the owner's
08.11.2026 5-GB capacity decision, the former 500/700-MB *logical database*
thresholds must not accelerate cold offload. With fresh, verified Render provider
measurements below 50% of the physical 5-GB capacity, cold payload writers
skip original replacement; independently verified backups and measurements
continue. At higher occupancy, the cadence may increase only on trusted volume
measurements; age alone must not be equated with a completed, unused business
window. Retention and in-use evidence must be checked before future expansion
of eligible families. No implicit purge is permitted. Logical JSON shrinkage
is not physical disk space recovered.

### Proactive finalized comparisons (11.11.2026)

Physical 5-GB occupancy controls urgency, but a final, self-contained
comparison case may be archived at comfortable occupancy. The exception
applies ONLY to complete entry/exit comparisons at least 24 hours old with
every arm terminal, all full original fields present where a trade closed,
and an unchanged local evaluation projection. Each small batch still needs
fresh independent AES-GCM/remote-download/isolated restore/recovery-key
evidence, recent provider WAL/scratch headroom, exact per-row reader
equality, compare-and-swap and rollback. Source clocks and the local
evaluation remain unchanged. No plaintext deletion is authorized.

Age-only Gold analysis, market metrics, learning observations, active
simulations, products, trades, signals, push and operational evidence remain
blocked from automatic replacement at any occupancy until separately
verified as no longer needed; age never establishes that
they are unused. An unavailable proof leaves all originals in PostgreSQL.
A common nonblocking PostgreSQL advisory lock now serializes scheduled
full exports, cold-payload writers and standard storage maintenance; a busy
export does not consume its daily attempt. Existing bounded batches, backoff,
weekend limits and safety checks remain. This does not prove physical bytes
freed, nor does it authorize a general purge.


## Tests

`python -m unittest test_archive_worker test_evidence_archive test_drive_evidence_archive`
The existing CI PostgreSQL service checks actual COPY restore, same-database TEMP
isolation, exact values, duplicate preservation, corruption rejection and untouched
source rows. Mock tests cover quota failure, remote proof gating and daily claims.
Synthetic success is not proof of production export or restoration.

## Owner Google connection page

`https://bob-private-scanner.onrender.com/archive/connect` requires the existing
Bob browser login and enrolled daily factor. Register the fixed callback
`https://bob-private-scanner.onrender.com/archive/connect/callback` on the Google
**Web application** client. Upload its downloaded JSON using the page's file
picker, never a chat, issue, repository, or email. Endpoint URLs in uploaded JSON
are ignored. The push service stores only Fernet-encrypted configuration in
`bob_settings`, using a domain-separated key derived from its existing runtime
secret. Rotating that secret requires reconnecting Google. Settings are excluded
from evidence exports.

The owner explicitly starts Google consent. Only `drive.file` is requested, with
offline consent, PKCE, ten-minute state bound to the Bob browser session, and
transactional one-use consumption before token exchange. Provider errors and
credentials are redacted. Upload and start require exact Origin and CSRF checks.
No new service, paid resource, email, source deletion or archive activation occurs.
If login expires, log into Bob and reopen `/archive/connect` to restart consent.

This page is the credential bootstrap, not archive activation. The encrypted-store
runtime bridge loads the credentials internally. A folder ID alone does not grant
`drive.file` access; the preparation flow creates an app-owned folder and verifies
its placement. Real production export, remote download and isolated restore must
still pass before reporting a verified archive. Synthetic tests do not prove it.

## Bounded v2 canonicalization

Source COPY performs no SQL sort. The worker sorts escaped COPY records in
2 MiB chunks with a 16 MiB single-record ceiling, then pairwise merges scratch
files. The 512 MiB total raw-byte limit remains enforced; no row is omitted or
truncated to fit. Export and restore use identical byte ordering, preserving
duplicates. Insufficient scratch space, oversized rows or incomplete streams fail
closed. Production never allocates a temporary sort file for this export.

The changed canonical order uses manifest v2. The worker uses a new
`bob_archive_runs_v2` daily claim ledger, retaining the old v1 ledger unchanged
for diagnosis. This allows one corrected v2 attempt after a failed v1 attempt;
failed v2 attempts are not automatically repeated on the same UTC day. Safe
phase names identify export/restore/upload failures without exposing credentials.

## Segmented v3 snapshot

The live v2 export stopped safely at 512 MiB raw COPY bytes. v3 separates the
512 MiB compressed/download ceiling from a 4 GiB streamed raw snapshot ceiling.
COPY is split only between complete records into at most 32 MiB segments. Each
segment is sorted on worker scratch and written into one ZIP (raw DEFLATE via ISA-L level 1 for daily Drive COPY members,
standard zlib level 1 for the manifest and as compatibility fallback); neither 4 GiB of scratch nor RAM is allocated. Sort scratch and restoration
remain bounded by one segment. Individual records still have a 16 MiB ceiling.

The source remains one repeatable-read, read-only snapshot. Every segment records
its table, columns, sequence, row count and SHA-256. Restore validates each segment
and rolls back its transaction before the next, releasing temporary database disk.
The receipt reports distinct tables, segments and total rows; it is emitted only
after *all* segments pass both local and remote-download restoration. No rows are
skipped to fit a budget. A full or corrupt archive fails without a success receipt.
The v3 daily ledger retains both earlier ledgers unchanged.

## Archive metadata connection and explicit retry

Short metadata operations use one sequential direct connection with 10-second
connect/statement and 3-second lock timeouts; they do not borrow from the busy
application pool. Export and restore connections remain separate and bounded.
A receipt-write failure is reported separately, preserving the original error
or verified remote proof. No exception messages or credentials are exposed.

The additive attempt ledger imports prior v3 claims as `scheduled` without
changing old rows. BOB_ARCHIVE_ATTEMPT defaults to `scheduled`; an operator may
set a new alphanumeric/dash/underscore attempt ID for a deliberate same-day
retry. The same ID cannot repeat that day, including across restarts. This is
not automatic retry after an ambiguous upload or interrupted attempt.

## Drive ZIP capacity

The Drive worker uses the existing export once. The per-entry encoder is local
to the fresh COPY writer. No compression runs on PostgreSQL. A missing encoder
or unsupported writer layout leaves the original ZIP writer in place. A write
failure stops the export without a second snapshot. The manifest format, 512 MiB
ZIP limit, raw limits, quota preflight, encryption and both restore checks stay
in force. The verified receipt adds archiveZipBytes, archiveZipReserveBytes and
compactSegments. The ZIP size does not include the encryption envelope.
Different compressors can produce different container digests. Always retain
each original ZIP digest and encrypted anchor. Never reconstruct an exact delta
base from a different encoding. Revert the compact_drive argument to False to
restore the previous encoding for future snapshots. Existing recovery tools
need no ISA-L installation.
