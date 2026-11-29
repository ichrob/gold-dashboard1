CREATE TABLE IF NOT EXISTS bob_status_views_v1 (
  name TEXT NOT NULL, key TEXT NOT NULL, at REAL NOT NULL, payload TEXT NOT NULL,
  PRIMARY KEY(name,key)
);
CREATE INDEX IF NOT EXISTS bob_status_views_recent ON bob_status_views_v1(name,at DESC);
