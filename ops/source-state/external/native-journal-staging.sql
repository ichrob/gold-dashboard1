-- Sixth isolated destination for source v1 status snapshots.
CREATE TABLE IF NOT EXISTS bob_next_status_views_v1 (
  name TEXT NOT NULL, key TEXT NOT NULL, at REAL NOT NULL, payload TEXT NOT NULL,
  PRIMARY KEY(name,key)
);

-- Restore the verified cursor separately. An empty table fails closed.
CREATE TABLE IF NOT EXISTS bob_next_operations_archive_cursor_v1 (
  singleton INTEGER PRIMARY KEY CHECK(singleton=1), received REAL NOT NULL,
  event_id TEXT NOT NULL, generation INTEGER NOT NULL
);
CREATE TRIGGER IF NOT EXISTS bob_next_operations_archive_late_v1
AFTER INSERT ON bob_next_operations_v1 WHEN NEW.received < unixepoch()-86400
BEGIN
  UPDATE bob_next_operations_archive_cursor_v1
  SET generation=generation+1,
      event_id=CASE WHEN NEW.received<=received THEN '' ELSE event_id END,
      received=min(received,NEW.received)
  WHERE singleton=1;
END;
