"""Transactional storage for per-source reliability state and hourly counters."""
import json


def init(conn):
    conn.execute('ALTER TABLE bob_source_reliability ADD COLUMN IF NOT EXISTS split BOOLEAN NOT NULL DEFAULT FALSE')
    conn.execute('''CREATE TABLE IF NOT EXISTS bob_source_state (
        source TEXT PRIMARY KEY, payload JSONB NOT NULL)''')
    conn.execute('''CREATE TABLE IF NOT EXISTS bob_source_hour_history (
        source TEXT PRIMARY KEY, hours JSONB NOT NULL)''')


def read(conn):
    # One statement snapshot: a concurrent migration or heartbeat cannot mix
    # a new set of counters with the previous source state.
    rows = conn.execute("""WITH control AS MATERIALIZED (
            SELECT split,payload FROM bob_source_reliability WHERE id=1)
        SELECT NULL::text, payload FROM control WHERE NOT split
        UNION ALL
        SELECT s.source, CASE WHEN h.hours IS NULL THEN s.payload ELSE
            s.payload || jsonb_build_object('availabilityHours',
                h.hours || COALESCE(s.payload->'availabilityHours','{}'::jsonb)) END
        FROM bob_source_state s LEFT JOIN bob_source_hour_history h USING(source)
        WHERE (SELECT split FROM control)""")
    result = {}
    for source, payload in rows:
        if source is None:
            return payload
        result[source] = payload
    return result


def write_changes(conn, before, changes):
    states, histories = {}, {}
    for source, row in changes.items():
        state, history = split_hours(row)
        states[source] = state
        _, old_history = split_hours(before.get(source, {}))
        if history != old_history:
            histories[source] = history
    if states:
        conn.execute("""INSERT INTO bob_source_state AS s SELECT key,value FROM jsonb_each(%s::jsonb)
            ON CONFLICT(source) DO UPDATE SET payload=excluded.payload
            WHERE s.payload IS DISTINCT FROM excluded.payload""", (json.dumps(states, allow_nan=False),))
    if histories:
        conn.execute("""INSERT INTO bob_source_hour_history AS h SELECT key,value FROM jsonb_each(%s::jsonb)
            ON CONFLICT(source) DO UPDATE SET hours=excluded.hours
            WHERE h.hours IS DISTINCT FROM excluded.hours""", (json.dumps(histories, allow_nan=False),))


def split_hours(row):
    """Keep only the newest hour in the frequently updated source record."""
    hours = row.get('availabilityHours')
    if not hours:
        return row, {}
    newest = max(hours, key=int)
    history = hours.copy()
    current = history.pop(newest)
    return dict(row, availabilityHours={newest: current}), history
