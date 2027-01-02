# Backblaze B2: optional guarded archive integration

This draft changes the existing journal archive command so new snapshots
require guarded publication and restores require a pinned version.
The draft starts no service, cron job, Aiven task, or Render build. Keep the
current backup path in service until its existing owner has configured and
verified the guarded replacement under the acceptance conditions below.

## Authority and placement

* The active D1/R2 readers and writers remain authoritative until their
  independent parity, restore and in-flight barriers pass.
* The existing simulation ledger remains the single booking authority.
  B2 may hold immutable **completed** checkpoint/evidence copies, never
  book an account, replay trades or act as a live database.
* Historical candles, study outputs, retrospective research and diagnostics
  are eligible only when finalized, independently verified and permitted by
  the original data provider's terms. Reuse an existing verified object
  reference rather than create an equivalent copy. A separate disaster-recovery
  copy must be explicitly justified by the owner.
* Keep existing independent recovery paths and originals until a concrete
  replacement is restored and all dependent readers agree. Do not install
  AIStore or create another cache/host in this rollout.

## Account-wide admission

The owner's existing private, free external execution environment must have
affirmative, current evidence of B2 storage including older/hidden versions,
pending uploads and all other account activity; effective zero-cost account
caps; daily and monthly free download allowance; remaining daily Class B and
C request capacity under the account's effective caps; no chargeable Class D
event notification activity; and all producers' participation in a single ledger.
Backblaze pricing/limits must be re-verified before changing this policy.
The code has no provider billing connection and does not infer a hard cap
from a generic plan label or from one bucket's listing.

Use the existing authorized external libSQL ledger, only if its free
capacity, access scope and transactional semantics have been verified. Apply
the two `DDL` statements explicitly and insert exactly one scope row with
the B2 S3 canonical owner ID. Never provision or reset a ledger automatically.
The new CLI requires the existing private executor configuration; its target
bucket and canonical account scope must be independently bound to
`B2_GUARDED_BUCKET` and `B2_GUARDED_SCOPE`. Credentials remain private.

The quota receipt has exactly the fields in `B2Usage`. Time is an ISO-8601
timestamp with timezone. Byte counts must be conservative integers inclusive
of delayed provider usage. Its affirmative flags are assertions from an
authorized current provider/owner evidence process, **not** synthetic
defaults or proof just because a JSON file exists.

The source receipt is separately bound to the exact SHA-256, uncompressed
byte count, timezone-aware timestamp, finality, original-data verification,
archive rights and cross-provider inventory. See `source_admission` for the
exact required fields. It must be derived from existing owner evidence.
If the same content already has a verified reference, deny a new publication
unless an independent backup is already authorized.

Both receipts must be at most five minutes old, on the current UTC day.
Optional transfers are bounded to 16 MiB compressed / 128 MiB original per
attempt, 8 GB total account storage (7 GB warning target), no more than the
verified daily and monthly download reserves, and at most 1 GB daily
download budget. The same atomic claim reserves one Class B GetObject and
one Class C GetBucketAcl per attempt. Publication reserves a second Class C
request for ListObjectVersions. Backblaze lists these classes in its
[transaction pricing reference](https://www.backblaze.com/cloud-storage/transaction-pricing).
The owner reports the remaining request capacity after accounting for
provider reporting delay. Every retained claim counts against both limits,
including claims from previous days or attempts with ambiguous outcomes.
The existing ledger stores the transfer type through its upload byte count.
Explicit operator reconciliation needs verified account/transfer coverage
and no in-flight requests; this patch implements no automatic reset.

## Use the existing archive owner

Snapshot publication through `verify_archive.py` requires guarded mode. In addition to
the current source snapshot and bucket options, pass:

* `--guarded-proof-file`: private current account quota receipt.
* `--guarded-source-proof-file`: private current exact source decision
  (publication only, required).
* `--reservation-id`: unique, never-reused one-attempt identity.
* `--guarded-result-file`: new private path for immutable version, both byte
  receipts, source digest and restored table counts. The complete private
  receipt is published atomically on the same filesystem without overwrite.

For independent restore use the existing pinned restore options
(`--restore-sha256`, `--source-bytes`, `--version-id`,
`--gzip-sha256`, `--gzip-bytes`) plus the quota, reservation and result
options, without source-decision file. The existing manual restore accepts
the same pinned identity with a fresh `JOURNAL_FREE_RESERVE` before the
provider request. Only the guarded path makes a shared atomic reservation.

The guarded publisher and pinned restore require all six journal tables.
The guard rechecks applicable receipts before every provider request.
The optional publisher verifies the private bucket owner, checks versions
including hidden markers, issues at most one upload, independently reads the
exact returned version, and runs the existing gzip digest and SQLite
integrity/FK/original-health checks. An existing single identical version is
read instead of published; ambiguous version/response stops the attempt.
No retry after ambiguous publication and no automatic removal of reservations.
Separate read claims consume the same external egress budget.

## Acceptance before activation

1. Record current account-wide provider caps and storage/download/event
   evidence privately, with all existing B2 writers inventoried.
2. Confirm this single shared external ledger and a real atomic contention
   test on an isolated free target (SQLite unit tests alone are not libSQL
   live evidence). Verify complete producer coverage, recovery and duplicate
   handling, including the older history and journal publisher paths.
3. Exercise one naturally due, authorized existing completed journal archive;
   **no extra Render export**. Verify its independent version-bound restore
   on the existing external executor. Inspect delayed quota metrics.
4. Extend the same guarded policy to other archive types within existing
   owners, only after per-type original/reader parity and proven license.
   The SQL snapshot adapter is not a gold-candle or simulation archive writer.
5. No active source/reader or simulation change until equivalence, restore,
   exclusive authority and resource evidence is complete. Measure natural
   before/after Render/PG access, CPU/RAM/physical storage through the existing
   witnesses, not additional probes.

In any unresolved case retain current authorities, evidence and recovery
paths. No new provider, paid resources, extra Render activity or deletion.
