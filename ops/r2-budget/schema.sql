-- Isolated D1 candidate, not automatically installed. No live snapshot writer.
CREATE TABLE IF NOT EXISTS bob_r2_budget_state_v1 (
  singleton INTEGER PRIMARY KEY CHECK (singleton = 1),
  period_start_ms INTEGER NOT NULL,
  period_end_ms INTEGER NOT NULL CHECK (period_end_ms > period_start_ms),
  observed_ms INTEGER NOT NULL CHECK (observed_ms >= period_start_ms AND observed_ms < period_end_ms),
  coverage_verified INTEGER NOT NULL CHECK (coverage_verified IN (0,1)),
  standard_only INTEGER NOT NULL CHECK (standard_only IN (0,1)),
  peak_bytes_upper INTEGER NOT NULL CHECK (peak_bytes_upper >= 0),
  class_a_upper INTEGER NOT NULL CHECK (class_a_upper >= 0),
  class_b_upper INTEGER NOT NULL CHECK (class_b_upper >= 0),
  reserved_bytes INTEGER NOT NULL DEFAULT 0 CHECK (reserved_bytes >= 0),
  reserved_a INTEGER NOT NULL DEFAULT 0 CHECK (reserved_a >= 0),
  reserved_b INTEGER NOT NULL DEFAULT 0 CHECK (reserved_b >= 0)
) STRICT;
CREATE TABLE IF NOT EXISTS bob_r2_budget_reservations_v1 (
  reservation_id TEXT PRIMARY KEY CHECK (length(reservation_id) BETWEEN 1 AND 96),
  now_ms INTEGER NOT NULL,
  bytes INTEGER NOT NULL CHECK (bytes BETWEEN 0 AND 9000000000),
  class_a INTEGER NOT NULL CHECK (class_a BETWEEN 0 AND 900000),
  class_b INTEGER NOT NULL CHECK (class_b BETWEEN 0 AND 9000000),
  CHECK (class_a + class_b > 0),
  CHECK (bytes = 0 OR class_a > 0)
) STRICT;
-- The DB clock is authoritative for all validity boundaries. SQLite's 'now'
-- is consistent within one statement. The request timestamp is only a skew check.
CREATE VIEW IF NOT EXISTS bob_r2_budget_status_v1 AS
WITH totals AS (
  SELECT *, (CAST(strftime('%s','now') AS INTEGER)*1000 + CAST(substr(strftime('%f','now'),4,3) AS INTEGER)) AS db_now_ms,
    peak_bytes_upper + reserved_bytes AS total_bytes,
    class_a_upper + reserved_a AS total_a,
    class_b_upper + reserved_b AS total_b
  FROM bob_r2_budget_state_v1
)
SELECT *, CASE
  WHEN coverage_verified != 1 OR standard_only != 1
    OR db_now_ms < observed_ms OR db_now_ms - observed_ms > 300000
    OR db_now_ms < period_start_ms OR db_now_ms >= period_end_ms
    -- Only the actual UTC billing month may authorize a reservation.
    -- A plausible but shortened, shifted or extended period is not evidence.
    OR period_start_ms != CAST(strftime('%s','now','start of month') AS INTEGER)*1000
    OR period_end_ms != CAST(strftime('%s','now','start of month','+1 month') AS INTEGER)*1000
    THEN 'unknown'
  WHEN total_bytes >= 9000000000 OR total_a >= 900000 OR total_b >= 9000000 THEN 'stop'
  WHEN total_bytes >= 7000000000 OR total_a >= 700000 OR total_b >= 7000000 THEN 'warning'
  ELSE 'normal' END AS level
FROM totals;
-- Never authorize an unverified account, expired period, or stale observation.
-- RAISE(ABORT) and the trigger's update are part of the same SQLite statement.
CREATE TRIGGER IF NOT EXISTS bob_r2_budget_reserve_v1
BEFORE INSERT ON bob_r2_budget_reservations_v1
BEGIN
  SELECT CASE WHEN NOT EXISTS (
    SELECT 1 FROM bob_r2_budget_status_v1
    WHERE singleton = 1 AND level IN ('normal','warning')
      AND abs(NEW.now_ms - db_now_ms) <= 10000
      AND total_bytes <= 9000000000 - NEW.bytes
      AND total_a <= 900000 - NEW.class_a
      AND total_b <= 9000000 - NEW.class_b
  ) THEN RAISE(ABORT, 'r2-budget-denied') END;
END;
CREATE TRIGGER IF NOT EXISTS bob_r2_budget_commit_v1
AFTER INSERT ON bob_r2_budget_reservations_v1
BEGIN
  UPDATE bob_r2_budget_state_v1 SET
    reserved_bytes = reserved_bytes + NEW.bytes,
    reserved_a = reserved_a + NEW.class_a,
    reserved_b = reserved_b + NEW.class_b
  WHERE singleton = 1;
END;
