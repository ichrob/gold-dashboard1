-- One registered booking service for each cohort. Live balances are held in its
-- private ledger. A replacement owner requires an explicit reconciled transfer.
CREATE TABLE IF NOT EXISTS bob_classic_writer_owner_v1(
  cohort TEXT PRIMARY KEY,
  owner TEXT NOT NULL UNIQUE,
  runtime TEXT NOT NULL CHECK(runtime='samsung-local-sqlite-v1'),
  policy_sha TEXT NOT NULL CHECK(length(policy_sha)=64)
);
