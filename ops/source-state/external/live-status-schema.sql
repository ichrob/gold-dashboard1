CREATE TABLE IF NOT EXISTS bob_current_status_v2 (
  name TEXT NOT NULL,
  key TEXT NOT NULL,
  ord TEXT NOT NULL,
  stamp TEXT NOT NULL,
  payload TEXT NOT NULL,
  PRIMARY KEY (name, key)
);
