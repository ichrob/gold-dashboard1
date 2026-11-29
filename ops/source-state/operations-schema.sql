CREATE TABLE IF NOT EXISTS bob_operations_v1(
  id TEXT PRIMARY KEY, stage TEXT NOT NULL, observed REAL NOT NULL,
  received REAL NOT NULL, event TEXT NOT NULL CHECK(json_valid(event))
);
CREATE INDEX IF NOT EXISTS bob_operations_sample ON bob_operations_v1(stage,received DESC);
CREATE INDEX IF NOT EXISTS bob_operations_age ON bob_operations_v1(received);
CREATE TABLE IF NOT EXISTS bob_operation_codes_v1(
  code TEXT NOT NULL, observed REAL NOT NULL, event_id TEXT NOT NULL REFERENCES bob_operations_v1(id) ON DELETE CASCADE,
  good INTEGER NOT NULL, bad INTEGER NOT NULL, PRIMARY KEY(code,observed,event_id)
);
CREATE INDEX IF NOT EXISTS bob_operation_code_event ON bob_operation_codes_v1(event_id);
