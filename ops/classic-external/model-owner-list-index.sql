-- Private D1 migration before activating Classic's persistent list reader.
-- ASC keys are scanned backwards: upload, widest membership, then rowid.
CREATE INDEX IF NOT EXISTS bob_classic_owner_upload_v1 ON bob_handset_runs_v1 (
  julianday(json_extract(payload,'$.originalList.uploadedAt')),
  json_array_length(payload,'$.isins')
) WHERE CASE WHEN json_valid(payload) THEN json_extract(payload,'$.scope') END='unverified-app-observations-not-market-inputs';
