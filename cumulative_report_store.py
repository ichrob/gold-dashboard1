"""Normalized cumulative report storage and conservative envelope retention.

New, isolated tables only. No existing Bob report/evidence table is modified.
Each immutable entry is stored once per family; a snapshot is a small generation
marker. Readers reconstruct cumulative content page by page. Source adapters
must establish stable entry identity and completeness before migration.
"""
import hashlib
import json
from storage_lifecycle_policy import REDUNDANT_REPORT_GRACE_HOURS

FAMILIES = frozenset(("research", "diagnostics", "studies", "simulations", "improvements"))
MAX_ENTRIES_PER_BATCH = 64
MAX_ENTRY_BYTES = 16384
MAX_BATCH_BYTES = 262144
MAX_PRUNE = 32
MAX_PAGE = 64


def _family(family):
    if family not in FAMILIES:
        raise ValueError("unknown report family")
    return family


def _entries(entries):
    if not isinstance(entries, (list, tuple)) or not 0 < len(entries) <= MAX_ENTRIES_PER_BATCH:
        raise ValueError("invalid entry batch")
    result = {}
    total = 0
    for entry in entries:
        # Identity and provenance are part of the immutable record, not just
        # the numeric result. Different observation times must not collapse.
        if (not isinstance(entry, dict)
                or set(entry) != {"sourceId", "record"}
                or not isinstance(entry["sourceId"], str)
                or not 0 < len(entry["sourceId"]) <= 256
                or not isinstance(entry["record"], dict)):
            raise ValueError("invalid report entry")
        raw = json.dumps(entry, sort_keys=True, ensure_ascii=True,
                         allow_nan=False, separators=(",", ":"))
        encoded = raw.encode("utf-8")
        total += len(encoded)
        if len(encoded) > MAX_ENTRY_BYTES or total > MAX_BATCH_BYTES:
            raise ValueError("report entry budget exceeded")
        digest = hashlib.sha256(encoded).hexdigest()
        result[digest] = raw
    return result


def init(conn):
    """Explicit isolated schema setup; not invoked on existing live startup."""
    conn.execute("""CREATE TABLE IF NOT EXISTS bob_cumulative_report_stream_v1 (
        family TEXT PRIMARY KEY, generation BIGINT NOT NULL DEFAULT 0,
        entry_count BIGINT NOT NULL DEFAULT 0,
        CHECK(generation >= 0 AND entry_count >= 0))""")
    conn.execute("""CREATE TABLE IF NOT EXISTS bob_cumulative_report_entry_v1 (
        family TEXT NOT NULL REFERENCES bob_cumulative_report_stream_v1(family),
        digest TEXT NOT NULL, first_generation BIGINT NOT NULL CHECK(first_generation > 0),
        payload TEXT NOT NULL CHECK(octet_length(payload) <= 16384),
        CHECK(digest = encode(sha256(convert_to(payload,'UTF8')),'hex')),
        PRIMARY KEY(family,digest))""")
    conn.execute("""CREATE INDEX IF NOT EXISTS bob_cumulative_report_entry_generation_v1
        ON bob_cumulative_report_entry_v1(family,first_generation,digest)""")
    conn.execute("""CREATE TABLE IF NOT EXISTS bob_cumulative_report_snapshot_v1 (
        family TEXT NOT NULL REFERENCES bob_cumulative_report_stream_v1(family),
        generation BIGINT NOT NULL CHECK(generation > 0),
        entry_count BIGINT NOT NULL CHECK(entry_count > 0),
        created_at TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp(),
        superseded_at TIMESTAMPTZ,
        CHECK(superseded_at IS NULL OR superseded_at >= created_at),
        PRIMARY KEY(family,generation))""")


def _require_idle(conn):
    # An idle autocommit connection gives each public operation its own
    # committed transaction. No publication from a transaction that may roll back.
    if not getattr(conn, "autocommit", False) or conn.info.transaction_status != 0:
        raise ValueError("idle dedicated autocommit connection required")


def _limits(conn):
    conn.execute("SET LOCAL statement_timeout='2s'")
    conn.execute("SET LOCAL lock_timeout='200ms'")


def append_snapshot(conn, family, entries):
    """Atomically add new immutable entries and publish one cumulative marker.

    Repeating identical entries creates neither an entry nor a new marker.
    A changed record with the same sourceId is a distinct revision and remains
    preserved. The marker contains every earlier generation, by construction.
    """
    family = _family(family)
    batch = _entries(entries)
    _require_idle(conn)
    with conn.transaction():
        _limits(conn)
        conn.execute("""INSERT INTO bob_cumulative_report_stream_v1(family)
            VALUES(%s) ON CONFLICT(family) DO NOTHING""", (family,))
        generation, count = conn.execute("""SELECT generation,entry_count
            FROM bob_cumulative_report_stream_v1 WHERE family=%s FOR UPDATE""",
            (family,)).fetchone()
        new_generation = generation + 1
        added = 0
        for digest, raw in batch.items():
            row = conn.execute("""INSERT INTO bob_cumulative_report_entry_v1
                (family,digest,first_generation,payload) VALUES(%s,%s,%s,%s)
                ON CONFLICT(family,digest) DO NOTHING RETURNING digest""",
                (family,digest,new_generation,raw)).fetchone()
            if row:
                added += 1
            else:
                stored = conn.execute("""SELECT payload,first_generation
                    FROM bob_cumulative_report_entry_v1 WHERE family=%s AND digest=%s""",
                    (family,digest)).fetchone()
                if not stored or stored[0] != raw or not 0 < stored[1] <= new_generation:
                    raise ValueError("entry readback mismatch")
        if not added:
            return {"status": "unchanged", "generation": generation, "entryCount": count}
        if generation:
            changed = conn.execute("""UPDATE bob_cumulative_report_snapshot_v1
                SET superseded_at=clock_timestamp()
                WHERE family=%s AND generation=%s AND superseded_at IS NULL
                RETURNING generation""", (family,generation)).fetchone()
            if changed != (generation,):
                raise ValueError("previous snapshot missing")
        count += added
        conn.execute("""INSERT INTO bob_cumulative_report_snapshot_v1
            (family,generation,entry_count) VALUES(%s,%s,%s)""",
            (family,new_generation,count))
        conn.execute("""UPDATE bob_cumulative_report_stream_v1
            SET generation=%s,entry_count=%s WHERE family=%s""",
            (new_generation,count,family))
        marker = conn.execute("""SELECT entry_count FROM bob_cumulative_report_snapshot_v1
            WHERE family=%s AND generation=%s""", (family,new_generation)).fetchone()
        if marker != (count,):
            raise ValueError("snapshot readback mismatch")
    return {"status": "stored", "generation": new_generation,
            "entryCount": count, "newEntries": added}


def read_page(conn, family, generation, *, after=None, limit=32):
    """Read a retained cumulative marker and at most 64 immutable entries.

    Pagination is tied to a fixed generation; a newer report cannot change the
    page membership. A pruned marker is reported missing rather than relabeled.
    """
    family = _family(family)
    if type(generation) is not int or generation < 1 or type(limit) is not int or not 1 <= limit <= MAX_PAGE:
        raise ValueError("invalid report page")
    if after is not None and (not isinstance(after,str) or len(after)!=64
            or any(c not in "0123456789abcdef" for c in after)):
        raise ValueError("invalid report cursor")
    _require_idle(conn)
    with conn.transaction():
        conn.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY")
        _limits(conn)
        marker = conn.execute("""SELECT entry_count FROM bob_cumulative_report_snapshot_v1
            WHERE family=%s AND generation=%s""", (family,generation)).fetchone()
        if not marker:
            return {"status": "missing", "entries": []}
        rows = conn.execute("""SELECT digest,payload FROM bob_cumulative_report_entry_v1
            WHERE family=%s AND first_generation<=%s AND digest>%s
            ORDER BY digest LIMIT %s""", (family,generation,after or "",limit+1)).fetchall()
        for digest, raw in rows:
            if hashlib.sha256(raw.encode("utf-8")).hexdigest() != digest:
                raise ValueError("entry integrity mismatch")
        return {"status":"available","generation":generation,"entryCount":marker[0],
                "entries":[json.loads(raw) for _,raw in rows[:limit]],
                "nextAfter":rows[limit-1][0] if len(rows)>limit else None}


def prune_snapshots(conn, family, *, enabled=False, limit=MAX_PRUNE):
    """Remove only obsolete envelope markers, never original or library entries.

    Default off. Keep the latest two markers. Require at least 24 hours since
    supersession and actual stored prefix counts matching both retained markers.
    Atomic stream lock prevents racing appends. A mismatch leaves everything intact.
    """
    family = _family(family)
    if enabled is not True:
        return {"status":"disabled","removed":0}
    if type(limit) is not int or not 1 <= limit <= MAX_PRUNE:
        raise ValueError("invalid retention batch")
    _require_idle(conn)
    with conn.transaction():
        _limits(conn)
        state = conn.execute("""SELECT generation,entry_count
            FROM bob_cumulative_report_stream_v1 WHERE family=%s FOR UPDATE""",
            (family,)).fetchone()
        if not state or state[0]<3:
            return {"status":"insufficient-snapshots","removed":0}
        generation,count = state
        retained = conn.execute("""SELECT generation,entry_count
            FROM bob_cumulative_report_snapshot_v1 WHERE family=%s
            ORDER BY generation DESC LIMIT 2""",(family,)).fetchall()
        if (len(retained)!=2 or retained[0]!=(generation,count)
                or retained[1][0]!=generation-1):
            return {"status":"coverage-unconfirmed","removed":0}
        observed = conn.execute("""SELECT count(*),
            count(*) FILTER (WHERE first_generation<=%s),
            count(*) FILTER (WHERE first_generation>%s)
            FROM bob_cumulative_report_entry_v1 WHERE family=%s""",
            (generation-1,generation,family)).fetchone()
        if observed!=(count,retained[1][1],0):
            return {"status":"coverage-unconfirmed","removed":0}
        # No new archive or backup for redundant envelope markers: the
        # retained immutable entry library is the content, not a second copy.
        # Verify every candidate's own prefix too, not just the latest two.
        candidates = conn.execute("""SELECT generation,entry_count
            FROM bob_cumulative_report_snapshot_v1
            WHERE family=%s AND generation<%s
              AND superseded_at<=clock_timestamp()-make_interval(hours => %s)
            ORDER BY generation LIMIT %s""",(family,generation-1,REDUNDANT_REPORT_GRACE_HOURS,limit)).fetchall()
        if not candidates:
            return {"status":"checked","removed":0}
        checked = conn.execute("""SELECT s.generation,s.entry_count,
                (SELECT count(*) FROM bob_cumulative_report_entry_v1 e
                 WHERE e.family=s.family AND e.first_generation<=s.generation)
            FROM bob_cumulative_report_snapshot_v1 s
            WHERE s.family=%s AND s.generation=ANY(%s)
            ORDER BY s.generation""",(family,[g for g,_ in candidates])).fetchall()
        if checked != [(g,n,n) for g,n in candidates]:
            return {"status":"coverage-unconfirmed","removed":0}
        # Same transaction and family lock; delete only verified marker IDs.
        removed = conn.execute("""DELETE FROM bob_cumulative_report_snapshot_v1
            WHERE family=%s AND generation=ANY(%s)
              AND superseded_at<=clock_timestamp()-make_interval(hours => %s)
            RETURNING generation""",(family,[g for g,_ in candidates],REDUNDANT_REPORT_GRACE_HOURS)).fetchall()
        if sorted(g for (g,) in removed) != [g for g,_ in candidates]:
            raise ValueError("retention candidate changed")
        return {"status":"checked","removed":len(removed)}
