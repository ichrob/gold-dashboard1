-- Apply once after reviewing the existing D1 read/write and storage quotas.
-- The archive reader fails closed if this bounded resume index is absent.
CREATE INDEX IF NOT EXISTS bob_candle_d1_observation_archive_order
ON bob_candle_d1_revision_v1(d1_first_seen_ms,source_key,open_time,digest)
WHERE d1_first_seen_ms IS NOT NULL;
