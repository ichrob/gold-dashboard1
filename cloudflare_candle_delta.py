"""Staged Cloudflare D1 candle storage contract; not called by live Bob.

The authenticated publisher must supply an exact, verified previous snapshot
and the revision read from the external head. A D1 batch is atomic. Each
mutation is fenced by the newly claimed head, so stale writers cannot mutate
rows. No original revision is deleted. No production DDL or network access
is performed by this module.
"""
import hashlib
import json
import uuid

from candle_reliability import validated

SCHEMA = (
    """CREATE TABLE IF NOT EXISTS bob_candle_d1_head_v1(
    source_key TEXT PRIMARY KEY, revision INTEGER NOT NULL CHECK(revision>0),
    digest TEXT NOT NULL, latest INTEGER NOT NULL, row_count INTEGER NOT NULL
    CHECK(row_count BETWEEN 1 AND 2000), op TEXT NOT NULL)""",
    """CREATE TABLE IF NOT EXISTS bob_candle_d1_revision_v1(
    source_key TEXT NOT NULL, open_time INTEGER NOT NULL, digest TEXT NOT NULL,
    payload TEXT NOT NULL, d1_first_seen_ms INTEGER, PRIMARY KEY(source_key,open_time,digest)) WITHOUT ROWID""",
    """CREATE TABLE IF NOT EXISTS bob_candle_d1_current_v1(
    source_key TEXT NOT NULL, open_time INTEGER NOT NULL, digest TEXT NOT NULL,
    PRIMARY KEY(source_key,open_time),
    FOREIGN KEY(source_key,open_time,digest) REFERENCES
    bob_candle_d1_revision_v1(source_key,open_time,digest)) WITHOUT ROWID""",
)

def canonical(value):
    return json.dumps(value,ensure_ascii=True,sort_keys=True,
                      separators=(",",":"),allow_nan=False)

def digest(value):
    return hashlib.sha256(canonical(value).encode()).hexdigest()

def plan(key, old, new, expected_revision, *, now, operation=None):
    """Return parameterized SQL in atomic D1 batch order, or a no-op.

    Sender uses verified old data; receiver must authenticate and validate the
    complete new snapshot before deriving this plan, not accept arbitrary SQL.
    Bootstrap requires empty old and revision zero. No time/market inference.
    """
    if type(expected_revision) is not int or expected_revision<0:
        raise ValueError("invalid revision")
    old=validated(key,old,now)
    new=validated(key,new,now)
    if not new or bool(old)!=bool(expected_revision):
        raise ValueError("missing snapshot")
    if old and (new[-1]["openTime"]<old[-1]["openTime"] or
                (new[-1]["openTime"]==old[-1]["openTime"] and len(new)<len(old))):
        raise ValueError("stale or shortened snapshot")
    old_digest=digest(old)
    new_digest=digest(new)
    if old_digest==new_digest:
        return {"changed":0,"retired":0,"revision":expected_revision,
                "digest":new_digest,"batch":[]}
    previous={r["openTime"]:digest(r) for r in old}
    target={r["openTime"]:digest(r) for r in new}
    changed=[dict(clock=int(r["openTime"]),hash=target[r["openTime"]],
                  payload=canonical(r)) for r in new
             if previous.get(r["openTime"])!=target[r["openTime"]]]
    retired=[int(clock) for clock in previous if clock not in target]
    op=operation or uuid.uuid4().hex
    if not isinstance(op,str) or len(op)!=32 or any(c not in "0123456789abcdef" for c in op):
        raise ValueError("invalid operation")
    changes=canonical(changed)
    if len(changes.encode())>1500000:
        raise ValueError("batch payload exceeds stage limit")
    # Claim head only if both revision and old snapshot digest match.
    # Initial insert only at revision zero. Later writes cannot resurrect a
    # missing head. All statements must be executed by a single atomic batch.
    claim="""INSERT INTO bob_candle_d1_head_v1
      (source_key,revision,digest,latest,row_count,op)
      SELECT ?,?,?,?,?,? WHERE CAST(? AS INTEGER)=0 OR EXISTS(
        SELECT 1 FROM bob_candle_d1_head_v1 WHERE source_key=? AND revision=? AND digest=?)
      ON CONFLICT(source_key) DO UPDATE SET revision=excluded.revision,
      digest=excluded.digest,latest=excluded.latest,row_count=excluded.row_count,op=excluded.op
      WHERE bob_candle_d1_head_v1.revision=? AND bob_candle_d1_head_v1.digest=?
      AND (excluded.latest>bob_candle_d1_head_v1.latest OR
           (excluded.latest=bob_candle_d1_head_v1.latest AND
            excluded.row_count>=bob_candle_d1_head_v1.row_count))"""
    revision=expected_revision+1
    guard="""EXISTS(SELECT 1 FROM bob_candle_d1_head_v1
      WHERE source_key=? AND revision=? AND op=? AND digest=?)"""
    fence=(key,revision,op,new_digest)
    batch=[
        (claim,(key,revision,new_digest,int(new[-1]["openTime"]),len(new),op,
                expected_revision,key,expected_revision,old_digest,
                expected_revision,old_digest)),
        ("""INSERT INTO bob_candle_d1_revision_v1(source_key,open_time,digest,payload,d1_first_seen_ms)
          SELECT ?,json_extract(value,'$.clock'),json_extract(value,'$.hash'),
          json_extract(value,'$.payload'),CAST(ROUND((julianday('now')-2440587.5)*86400000) AS INTEGER)
          FROM json_each(?) WHERE """+guard+
         " ON CONFLICT(source_key,open_time,digest) DO NOTHING",(key,changes,*fence)),
        ("""INSERT INTO bob_candle_d1_current_v1(source_key,open_time,digest)
          SELECT ?,json_extract(value,'$.clock'),json_extract(value,'$.hash')
          FROM json_each(?) WHERE """+guard+
         " ON CONFLICT(source_key,open_time) DO UPDATE SET digest=excluded.digest"
         " WHERE bob_candle_d1_current_v1.digest<>excluded.digest",(key,changes,*fence)),
        ("DELETE FROM bob_candle_d1_current_v1 WHERE source_key=? AND open_time IN"
         " (SELECT value FROM json_each(?)) AND "+guard,(key,canonical(retired),*fence)),
        ("SELECT revision,digest,op,row_count FROM bob_candle_d1_head_v1 WHERE source_key=?",(key,)),
    ]
    return {"changed":len(changed),"retired":len(retired),"revision":revision,
            "digest":new_digest,"op":op,"batch":batch}

READ="""SELECT r.payload FROM bob_candle_d1_current_v1 c
JOIN bob_candle_d1_revision_v1 r ON r.source_key=c.source_key AND
r.open_time=c.open_time AND r.digest=c.digest WHERE c.source_key=? ORDER BY c.open_time"""

def check_readback(key, expected, rows, *, now):
    """Fail closed before any cutover. Compare complete original ordered rows."""
    expected=validated(key,expected,now)
    actual=validated(key,[json.loads(row[0]) for row in rows],now)
    return len(actual)==len(expected) and digest(actual)==digest(expected)
