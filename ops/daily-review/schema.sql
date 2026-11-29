CREATE TABLE IF NOT EXISTS bob_weekly_inputs_v1 (
    kind TEXT NOT NULL, slot INTEGER NOT NULL, rev INTEGER NOT NULL,
    day TEXT, valid INTEGER, price REAL, eligible INTEGER, original_at REAL,
    completed INTEGER, sign INTEGER, PRIMARY KEY(kind,slot)
) WITHOUT ROWID;
CREATE INDEX IF NOT EXISTS bob_weekly_inputs_day_v1 ON bob_weekly_inputs_v1(day,kind,slot);
CREATE TABLE IF NOT EXISTS bob_weekly_result_v1 (
    id INTEGER PRIMARY KEY CHECK(id=1), at INTEGER NOT NULL, payload TEXT NOT NULL
);
