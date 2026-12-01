-- One-time upgrade for the original revision table. Existing observation times are unknown.
ALTER TABLE bob_candle_d1_revision_v1 ADD COLUMN d1_first_seen_ms INTEGER;
