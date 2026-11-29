CREATE TABLE IF NOT EXISTS bob_intraday_dispatch_v1 (
  report_day TEXT PRIMARY KEY,
  lease TEXT,
  lease_until INTEGER NOT NULL DEFAULT 0,
  completed INTEGER NOT NULL DEFAULT 0
)
