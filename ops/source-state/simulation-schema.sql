CREATE TABLE IF NOT EXISTS bob_simulation_status_v1 (
    id INTEGER PRIMARY KEY CHECK(id=1),
    observed_at_ms INTEGER NOT NULL CHECK(observed_at_ms>0),
    payload TEXT NOT NULL CHECK(json_valid(payload) AND json_type(payload)='object')
);
