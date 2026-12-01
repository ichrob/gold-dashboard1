CREATE TABLE IF NOT EXISTS bob_window_report(name TEXT PRIMARY KEY, at REAL NOT NULL, payload TEXT NOT NULL CHECK(json_valid(payload)));
CREATE TABLE IF NOT EXISTS bob_window_inbox(id TEXT PRIMARY KEY, received REAL NOT NULL, payload TEXT NOT NULL CHECK(json_valid(payload)));
CREATE INDEX IF NOT EXISTS bob_window_inbox_received ON bob_window_inbox(received,id);
