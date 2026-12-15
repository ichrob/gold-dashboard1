# Final local cleanup transaction (reference; not callable by the released app)

The final transaction is deliberately separate from local lossless compaction,
upload acknowledgement, or the receipt verifier. It unlinks exactly one
eligible confirmed gzip only after a fresh independently signed restore receipt
has bound the immutable version and exact locally re-read original/gzip bytes.

All gates must be sourced from the protected owner/runtime state (not UI,
request or CI booleans): actual device acceptance, independent durable key
escrow, verified provider prefix lock, account-wide budget, self-contained
immutable catalog, explicit cleanup enable, and fresh complete active/fallback
inventory with idle status. The runtime must share ONE lifecycle lock across
all capture/outbox/archive/compaction writers and cleanup, and must prohibit
re-activation of a protected list during final removal; this reference is not
claiming those integrations already exist.

Inside the lock the transaction verifies the pinned original device signature,
the pinned distinct receipt signature, precise object version and precise
original gzip+raw SHA-256/length through EOF. The candidate policy protects
the newest three including ties, active/fallback and concurrent/pending data,
legacy or conflicting raw representations. Unknown filesystem identity blocks
rather than relying on a filename alone. Current recovery runtime size caps
are respected (8 MiB raw / 4 MiB gzip).

Before unlink, persist the exact canonical manifest, both signatures and
canonical restore receipt as a content-addressed small local journal; force
file and directory metadata, and verify the bytes. An incomplete journal
or ambiguous filesystem result does not justify deleting the source. The
external object also must independently retain its complete signed metadata
and remain recoverable without this journal or handset. Re-evaluate owner
snapshot, file identity, receipt age and candidate selection immediately
before unlink. Never delete an external object, an unconfirmed file, the
journal, a protocol, a simulation, or a directory. Directory fsync is verified
after local unlink; an ambiguous durability result is not counted as success.

Tests: python -m unittest -v test_handset_list_archive_cleanup.
The test creates all input data, archives and private-key pairs in a temporary
directory; Python independently decrypts/restores a synthetic stored object,
then Java verifies its proof and removes exactly the eligible synthetic gzip.
23 negative cases preserve all files (including changed protection snapshot,
lock/key/budget/catalog/device admission, signatures/version, stale proof,
content changes, interrupted journal, ties, protected/pending/legacy/raw).
This is neither a real provider transaction nor permission or evidence to
delete a Samsung file. Actual lifecycle lock + trusted owner snapshot,
privately enrolled key custody, production transport/restore and the
signed installed Android build must be accepted first.

## Actual Android rollout dependency

The application integration is tracked separately in #2674. Before release,
compile the exact protocol classes in the Android build, establish protected
scoped device enrollment, and persist each signed envelope and upload attempt
before using the HTTPS wire. A lost response must reconcile the exact stored
version instead of resealing. This reference PR does not change the currently
installed Stable APK and must not cause an Android release.
