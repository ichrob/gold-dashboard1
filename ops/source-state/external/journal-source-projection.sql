CREATE TABLE IF NOT EXISTS bob_next_d1_ordinals_v1 (
  ordinal INTEGER PRIMARY KEY, event_id TEXT NOT NULL UNIQUE REFERENCES bob_next_operations_v1(id),
  receipt TEXT NOT NULL REFERENCES bob_next_journal_slices_v1(digest)
);
CREATE TABLE IF NOT EXISTS bob_next_d1_legacy_v1 (
  code TEXT NOT NULL, observed REAL NOT NULL, event_id TEXT NOT NULL REFERENCES bob_next_d1_ordinals_v1(event_id),
  good INTEGER NOT NULL, bad INTEGER NOT NULL, PRIMARY KEY(code,observed,event_id)
);
CREATE INDEX IF NOT EXISTS bob_next_d1_legacy_event ON bob_next_d1_legacy_v1(event_id);
CREATE TABLE IF NOT EXISTS bob_next_d1_compact_members_v1 (
  event_id TEXT PRIMARY KEY REFERENCES bob_next_d1_ordinals_v1(event_id)
);
CREATE TABLE IF NOT EXISTS bob_next_d1_dictionary_v1 (
  receipt TEXT NOT NULL REFERENCES bob_next_journal_slices_v1(digest), code TEXT NOT NULL,
  flags TEXT NOT NULL, good INTEGER NOT NULL, bad INTEGER NOT NULL, PRIMARY KEY(receipt,code,flags)
);
CREATE TABLE IF NOT EXISTS bob_next_d1_repair_ordinals_v1 (
  ordinal INTEGER PRIMARY KEY, repair_id TEXT NOT NULL UNIQUE REFERENCES bob_next_repairs_v1(id),
  receipt TEXT NOT NULL REFERENCES bob_next_journal_slices_v1(digest)
);
CREATE TABLE IF NOT EXISTS bob_next_journal_status_snapshots_v1 (
  snapshot TEXT NOT NULL REFERENCES bob_next_journal_slices_v1(digest), name TEXT NOT NULL,
  key TEXT NOT NULL, at REAL NOT NULL, payload TEXT NOT NULL, PRIMARY KEY(snapshot,name,key)
);
CREATE VIEW IF NOT EXISTS bob_d1_operations_v1 AS
  SELECT o.id,o.stage,o.observed,o.received,o.event FROM bob_next_d1_ordinals_v1 m
  JOIN bob_next_journal_slices_v1 r ON r.digest=m.receipt AND r.complete=1
  JOIN bob_next_operations_v1 o ON o.id=m.event_id;
CREATE VIEW IF NOT EXISTS bob_d1_operation_codes_v1 AS
  SELECT l.code,l.observed,l.event_id,l.good,l.bad FROM bob_next_d1_legacy_v1 l
  JOIN bob_next_d1_ordinals_v1 m ON m.event_id=l.event_id
  JOIN bob_next_journal_slices_v1 r ON r.digest=m.receipt AND r.complete=1 AND r.stream='history'
  UNION ALL SELECT l.code,l.observed,l.event_id,l.good,l.bad FROM bob_next_operation_codes_v1 l
  JOIN bob_next_d1_ordinals_v1 m ON m.event_id=l.event_id
  JOIN bob_next_journal_slices_v1 r ON r.digest=m.receipt AND r.complete=1 AND r.stream='operations';
CREATE VIEW IF NOT EXISTS bob_d1_health_samples_v2 AS
  SELECT s.flags,s.observed,s.event_id FROM bob_next_health_samples_v2 s
  JOIN bob_next_d1_ordinals_v1 m ON m.event_id=s.event_id
  JOIN bob_next_journal_slices_v1 r ON r.digest=m.receipt AND r.complete=1
  WHERE r.stream='operations' OR EXISTS(SELECT 1 FROM bob_next_d1_compact_members_v1 h WHERE h.event_id=s.event_id);
CREATE VIEW IF NOT EXISTS bob_d1_health_flags_v2 AS
  SELECT f.code,f.flags,f.good,f.bad FROM bob_next_d1_dictionary_v1 f
  WHERE f.receipt=(SELECT digest FROM bob_next_journal_slices_v1
    WHERE stream='dictionary' AND complete=1 ORDER BY first_ord DESC LIMIT 1);
CREATE VIEW IF NOT EXISTS bob_d1_repairs_v1 AS
  SELECT o.id,o.kind,o.code,o.at,o.received FROM bob_next_d1_repair_ordinals_v1 m
  JOIN bob_next_journal_slices_v1 r ON r.digest=m.receipt AND r.complete=1
  JOIN bob_next_repairs_v1 o ON o.id=m.repair_id;
CREATE VIEW IF NOT EXISTS bob_d1_status_views_v1 AS
  SELECT name,key,at,payload FROM bob_next_journal_status_snapshots_v1
  WHERE snapshot=(SELECT digest FROM bob_next_journal_slices_v1
    WHERE stream='status' AND complete=1 ORDER BY first_ord DESC LIMIT 1);
