"""Persist heartbeat-only ticks without replacing a large unchanged JSONB value."""
import json


SHADOW = "bob_confirmed_scenario_shadow"
INTRADAY = "bob_independent_intraday_paper"


def read_sql(table, *, as_text=False):
    if table not in (SHADOW, INTRADAY):
        raise ValueError("unknown paper checkpoint")
    # One snapshot for the report, including while a legacy writer is deployed.
    value = """CASE WHEN clock.payload->'base' = body.payload->'checkedAt'
                       AND clock.payload->'startedAt' = body.payload->'startedAt'
                    THEN body.payload || jsonb_build_object('checkedAt', clock.payload->'at')
                    ELSE body.payload END"""
    cast = "::text" if as_text else ""
    return (f"SELECT ({value}){cast} FROM "
            f"(SELECT id, payload FROM {table} WHERE id=%s) body "
            f"LEFT JOIN {table} clock ON clock.id = body.id || ':heartbeat'")


def locked_checkpoint(conn, table, version):
    query = read_sql(table)
    locked = conn.execute(f"SELECT id FROM {table} WHERE id=%s FOR UPDATE",
                          (version,)).fetchone()
    if not locked:
        # An absent row cannot be row-locked. Serialize the initial insert.
        conn.execute("SELECT pg_advisory_xact_lock(hashtextextended(%s, 0))",
                     (table + ":" + version,))
        conn.execute(f"SELECT id FROM {table} WHERE id=%s FOR UPDATE", (version,))
    # READ COMMITTED takes a new snapshot after any wait for the writer lock.
    row = conn.execute(query, (version,)).fetchone()
    return row[0] if row else None


def store(conn, table, version, old, state):
    if table not in (SHADOW, INTRADAY):
        raise ValueError("unknown paper checkpoint")
    if old is not None:
        # JSON booleans must remain distinct from numbers. Key order is immaterial.
        def body(value):
            return json.dumps({k: v for k, v in value.items() if k != "checkedAt"},
                              allow_nan=False, sort_keys=True, separators=(",", ":"))
        if body(old) == body(state):
            if ("checkedAt" in old) == ("checkedAt" in state) and old.get("checkedAt") == state.get("checkedAt"):
                return
            if (type(old.get("startedAt")) is int and type(old.get("checkedAt")) is int
                    and type(state.get("checkedAt")) is int and state["checkedAt"] > old["checkedAt"]):
                conn.execute(f"""INSERT INTO {table}(id,payload)
                    SELECT id || ':heartbeat', jsonb_build_object(
                        'base',payload->'checkedAt','startedAt',payload->'startedAt',
                        'at',%s::bigint) FROM {table} WHERE id=%s
                    ON CONFLICT(id) DO UPDATE SET payload=EXCLUDED.payload""",
                             (state["checkedAt"], version))
                return
    conn.execute(f"""INSERT INTO {table}(id,payload) VALUES(%s,%s::jsonb)
        ON CONFLICT(id) DO UPDATE SET payload=EXCLUDED.payload
        WHERE {table}.payload IS DISTINCT FROM EXCLUDED.payload""",
                 (version, json.dumps(state, allow_nan=False)))
    if old is not None:
        conn.execute(f"DELETE FROM {table} WHERE id=%s", (version + ":heartbeat",))
