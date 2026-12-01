CREATE TABLE IF NOT EXISTS bob_handset_runs_v1 (
  digest TEXT PRIMARY KEY, payload TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS bob_handset_snapshot_v1 (
  scope TEXT PRIMARY KEY, observed INTEGER NOT NULL, received TEXT NOT NULL, payload TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS bob_handset_workflow_v1 (
  scope TEXT NOT NULL, report_id TEXT NOT NULL, payload TEXT NOT NULL, PRIMARY KEY(scope,report_id)
);
