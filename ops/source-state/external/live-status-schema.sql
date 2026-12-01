CREATE TABLE IF NOT EXISTS bob_current_status_v2 (
  name TEXT NOT NULL,
  key TEXT NOT NULL,
  ord TEXT NOT NULL,
  stamp TEXT NOT NULL,
  payload TEXT NOT NULL,
  PRIMARY KEY (name, key)
);

CREATE INDEX IF NOT EXISTS bob_status_filtered_order ON bob_current_status_v2(name,ord DESC,key) WHERE key!='default';

CREATE TRIGGER IF NOT EXISTS bob_status_keep_filtered
AFTER INSERT ON bob_current_status_v2 WHEN NEW.key != 'default'
BEGIN
  DELETE FROM bob_current_status_v2
  WHERE name=NEW.name AND key!='default' AND key NOT IN (
    SELECT key FROM bob_current_status_v2 WHERE name=NEW.name AND key!='default'
    ORDER BY ord DESC,key LIMIT 32
  );
END;
