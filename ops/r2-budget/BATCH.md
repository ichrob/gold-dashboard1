# Single-invocation R2 budget leases (staging)

The account-wide R2 admission must not add one D1 reservation per existing R2
request when the shared D1 write budget is already tight. This bounded adapter
reserves a conservative maximum once per logical invocation in the existing
D1 ledger. It burns the whole maximum on uncertainty and consumes each operation
synchronously before calling R2, making concurrent operations safe within the
lease. Never share or reuse an allowance across invocations. There is no delete,
multipart or unknown-length stream support. Standard-only storage is enforced.

All gates default closed; live use requires fresh protected D1 headroom and a
complete account-level R2 reservation coverage proof. The existing direct
producers must be migrated and tested with explicit per-invocation conservative
maximums; do not change running producers or mark coverage verified merely
because this adapter exists. A single D1 reservation involves the insert and
its trigger update; reducing reservation calls reduces incremental D1 writes.
Do not reset burned reservations on failures or reuse IDs after a timeout.

Tests: node --test ops/r2-budget/batch.test.mjs. These are mock provider/ledger
tests, not live admission or evidence that all producer paths are guarded.
