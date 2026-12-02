CREATE TABLE IF NOT EXISTS bob_operations_archive_cursor_v1 (
  singleton INTEGER PRIMARY KEY CHECK(singleton=1),
  received REAL NOT NULL,
  event_id TEXT NOT NULL,
  generation INTEGER NOT NULL
);
INSERT OR IGNORE INTO bob_operations_archive_cursor_v1 VALUES(1,-1.7976931348623157e308,'',0);

-- Live events arrive with their server receipt time. Only historical imports
-- can cross the seven-day archive boundary. Invalidate in-flight pages and
-- reopen an earlier timestamp when a late import lands behind the cursor.
CREATE TRIGGER IF NOT EXISTS bob_operations_archive_late_v1
AFTER INSERT ON bob_operations_v1 WHEN NEW.received < unixepoch()-86400
BEGIN
  UPDATE bob_operations_archive_cursor_v1
  SET generation=generation+1,
      event_id=CASE WHEN NEW.received<=received THEN '' ELSE event_id END,
      received=min(received,NEW.received)
  WHERE singleton=1;
END;
