-- Sixth isolated destination for source v1 status snapshots.
CREATE TABLE IF NOT EXISTS bob_next_status_views_v1 (
  name TEXT NOT NULL, key TEXT NOT NULL, at REAL NOT NULL, payload TEXT NOT NULL,
  PRIMARY KEY(name,key)
);
