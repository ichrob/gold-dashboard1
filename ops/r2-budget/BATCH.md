# Single-invocation R2 budget leases (staging)

The account-wide R2 admission must not add one D1 reservation per existing R2
request when the shared D1 write budget is already tight. This bounded adapter
reserves a conservative maximum once per logical invocation in the existing
D1 ledger. It burns the whole maximum on uncertainty and consumes each operation
synchronously before calling R2, making concurrent operations safe within the
lease. Never share or reuse an allowance across invocations. Explicitly sized streams use the runtime FixedLengthStream; there is no delete, multipart or unknown-length stream support. Standard-only storage is enforced.

All gates default closed; live use requires fresh protected D1 headroom and a
complete account-level R2 reservation coverage proof. The existing direct
producers must be migrated and tested with explicit per-invocation conservative
maximums; do not change running producers or mark coverage verified merely
because this adapter exists. A single D1 reservation involves the insert and
its trigger update; reducing reservation calls reduces incremental D1 writes.
Do not reset burned reservations on failures or reuse IDs after a timeout.

Tests: node --test ops/r2-budget/batch.test.mjs (11 mock regressions). CI also uses the existing pinned local Wrangler/workerd environment for actual ephemeral R2/D1 stream-length tests; never remote or a live coverage attestation. The existing private archive bridge has a bounded encrypted range-copy path (up to 75,000,000 bytes), making this support necessary before its migration. Failed or conditional puts still burn their reservations and are never retried automatically.
