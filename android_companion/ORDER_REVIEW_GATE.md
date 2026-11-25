# Order review gate — staged implementation

This branch adds a standalone Kotlin review gate and an app-private SQLite ledger. The existing DEGIRO preview workflow is unchanged. No broker confirmation click is added and no live order is sent by this code.

- Obtain the expected object from the owner-approved order draft and independently read all fields from the identified confirmation screen. No fallback from draft to observed values. Missing, ambiguous, stale or protected fields must set the observation incomplete or null.
- Normalize currency/minor units, side, type, validity and venue using only verified evidence. The current gate supports LIMIT, not MARKET or stop orders. ISIN checksums must be valid. OTC and Swiss DOTS labels are rejected even when both inputs match. Other venues still require independent evidence before production wiring.
- Total is conservative gross limit exposure plus fees for both sides, not net sell proceeds. Verify actual broker total semantics before wiring. Fee and account values are exact matches. Limit must match exactly; quote tolerance is expressed in basis points. The gate also checks the order cap, day cap, cash for BUY and integer overflow.
- Snapshot lifetime is 45 seconds by default, read freshness 2 seconds. The owner must explicitly approve the snapshot ID and hash locally. No remote intent or automatic approval. A fresh identical read taken strictly after Go and the same window identity are required; changes invalidate approval even within quote tolerance.
- Dry run defaults to true, never reserves an order ID and never touches the broker. Non-dry-run only reserves a durable ID and returns OWNER_HANDOFF_ONLY, not execution success. Reservation is intentionally never retried if an outcome is uncertain. The Go button must be wired to a trusted local owner control.
- SQLite audit contains financial data: keep it local, exclude it from cloud backups and remote diagnostics before production wiring; agree on retention and protection. Ledger failures must block. Do not interpret PASSED as EXECUTED.
- Before deployment, obtain representative DEGIRO confirmation-screen evidence (including venue, validity, fee, total and independently verified available balance/day usage), verify parser ambiguity/locale, wire owner UI and cancellation on window/app/session change, use stable order IDs across restarts, add device tests and run CI. Until then the original preview-only behaviour remains in effect.

No claim of broker submission, execution, installation or end-to-end validation is made.
