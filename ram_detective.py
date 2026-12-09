"""Opt-in, time-bounded PostgreSQL diagnostics. Logs only; never writes to DB.
A sample is SQL visibility, not resident RAM. Provider process/cache metrics
are required for physical attribution. No query text, clients or credentials.
"""
import datetime as dt
import json
import os
import threading
import time

INTERVAL = 15
MAX_WINDOW = 30 * 60
SQL = """SELECT backend_type,
 CASE WHEN state IS NULL THEN 'unknown'
      WHEN state IN ('active','idle','idle in transaction',
                     'idle in transaction (aborted)','disabled') THEN state
      ELSE 'other' END,
 CASE WHEN wait_event_type IN ('Lock','IO','LWLock','Client','IPC','Timeout',
                              'Activity','BufferPin','Extension') THEN wait_event_type
      ELSE 'unknown' END,
 count(*)::int
 FROM pg_stat_activity
 WHERE pid<>pg_backend_pid()
 AND (datname=current_database() OR datname IS NULL)
 GROUP BY 1,2,3 ORDER BY 1,2,3 LIMIT 100"""
COUNTERS = """SELECT extract(epoch FROM stats_reset),temp_files,temp_bytes,
 blks_read,blks_hit,xact_commit,xact_rollback,tup_inserted,tup_updated,tup_deleted
 FROM pg_stat_database WHERE datname=current_database()"""
VACUUM = """SELECT count(*)::int FROM pg_stat_progress_vacuum
 WHERE datname=current_database()"""
NAMES = ('statsResetAt','tempFiles','tempBytes','blocksRead','blocksHit',
         'commits','rollbacks','inserts','updates','deletes')
BACKENDS = frozenset(('client backend','autovacuum worker','autovacuum launcher',
 'background writer','checkpointer','walwriter','walsender','walreceiver',
 'parallel worker','logical replication launcher','logical replication worker',
 'startup','archiver','standalone backend','background worker'))
STATES = frozenset(('active','idle','idle in transaction',
 'idle in transaction (aborted)','disabled','unknown','other'))
WAITS = frozenset(('Lock','IO','LWLock','Client','IPC','Timeout','Activity',
 'BufferPin','Extension','unknown'))
_lock = threading.Lock()
_started = False

def deadline(value, now):
    try:
        end = dt.datetime.fromisoformat(value.replace('Z','+00:00'))
        if end.tzinfo is None:
            return None
        stamp = end.timestamp()
        return stamp if 0 < stamp-now <= MAX_WINDOW else None
    except (ValueError,TypeError,AttributeError,OverflowError):
        return None

MEMORY_QUERIES = (
    ('observerContexts', 'pg_catalog.pg_backend_memory_contexts',
     "SELECT sum(total_bytes),sum(used_bytes),sum(free_bytes) FROM pg_backend_memory_contexts",
     ('allocatedBytes','usedBytes','freeBytes')),
    ('sharedAllocations', 'pg_catalog.pg_shmem_allocations',
     "SELECT sum(allocated_size),sum(size) FROM pg_shmem_allocations",
     ('allocatedBytes','requestedBytes')),
)

def memory_details(conn):
    """Optional SQL allocator counts, never RSS or OS page cache.
    Each restricted view is isolated; denied access remains unknown.
    """
    result={}
    for key, relation, sql, fields in MEMORY_QUERIES:
        try:
            with conn.transaction():
                conn.execute("SET TRANSACTION READ ONLY")
                conn.execute("SET LOCAL statement_timeout='500ms'")
                conn.execute("SET LOCAL lock_timeout='100ms'")
                allowed=conn.execute(
                    "SELECT has_table_privilege(current_user,%s,'SELECT')",
                    (relation,)).fetchone()
                if not allowed or not allowed[0]:
                    result[key]={'status':'unavailable'}
                    continue
                row=conn.execute(sql).fetchone()
                if not row or any(v is None for v in row):
                    result[key]={'status':'unavailable'}
                else:
                    result[key]={'status':'observed', **{
                        field:int(v) for field,v in zip(fields,row)}}
        except Exception:
            result[key]={'status':'unavailable'}
    return result

BUFFER_FUNCTION = """SELECT n.nspname,
 pg_catalog.has_schema_privilege(current_user,n.oid,'USAGE'),
 pg_catalog.has_function_privilege(current_user,p.oid,'EXECUTE')
 FROM pg_catalog.pg_extension e
 JOIN pg_catalog.pg_depend d ON d.refobjid=e.oid
   AND d.refclassid='pg_catalog.pg_extension'::regclass
   AND d.classid='pg_catalog.pg_proc'::regclass AND d.deptype='e'
 JOIN pg_catalog.pg_proc p ON p.oid=d.objid
 JOIN pg_catalog.pg_namespace n ON n.oid=p.pronamespace
 WHERE e.extname='pg_buffercache' AND p.proname='pg_buffercache_summary'
   AND p.pronargs=0 AND p.prokind='f'"""

def buffer_cache_once(conn):
    """Aggregate shared-buffer occupancy only. Never install, grant or evict."""
    result = {'status':'unavailable', 'scope':'shared-buffer-occupancy-not-resident-memory'}
    try:
        with conn.transaction():
            conn.execute("SET TRANSACTION READ ONLY")
            conn.execute("SET LOCAL statement_timeout='500ms'")
            conn.execute("SET LOCAL lock_timeout='100ms'")
            conn.execute("SET LOCAL search_path=pg_catalog")
            candidates = conn.execute(BUFFER_FUNCTION).fetchall()
            if len(candidates) != 1:
                return dict(result, reason='summary-missing-or-ambiguous')
            schema, usage, execute = candidates[0]
            if not (usage and execute):
                return dict(result, reason='permission-not-confirmed')
            # Only the extension-owned function discovered above; quote identifier.
            qualified = '"' + schema.replace('"','""') + '".pg_buffercache_summary()'
            row = conn.execute(
                "SELECT buffers_used,buffers_unused,buffers_dirty,buffers_pinned,"
                "pg_catalog.current_setting('block_size')::bigint FROM " + qualified
            ).fetchone()
            if not row or len(row) != 5 or any(v is None for v in row):
                return dict(result, reason='invalid-summary')
            used, unused, dirty, pinned, block = map(int,row)
            if min(used,unused,dirty,pinned) < 0 or block <= 0:
                return dict(result, reason='invalid-summary')
            return dict(result, status='observed', buffersUsed=used,
                        buffersUnused=unused, buffersDirty=dirty, buffersPinned=pinned,
                        blockSizeBytes=block, usedBufferBytes=used*block,
                        totalBufferBytes=(used+unused)*block)
    except Exception:
        # Do not leak SQL, role names or credentials, and do not retry.
        return dict(result, reason='query-unavailable')

def sample(conn, detail=False):
    # One read-only transaction per observation, no held transaction during sleep.
    with conn.transaction():
        conn.execute("SET TRANSACTION READ ONLY")
        conn.execute("SET LOCAL statement_timeout='500ms'")
        conn.execute("SET LOCAL lock_timeout='100ms'")
        rows = conn.execute(SQL).fetchall()
        counters = conn.execute(COUNTERS).fetchone()
        vacuum = conn.execute(VACUUM).fetchone()
    result = dict(status='observed', atUtc=dt.datetime.now(dt.timezone.utc).isoformat(),
      scope='sql-activity-not-resident-memory', observerConnections=1,
      groups=[dict(backend=b if b in BACKENDS else 'other',
                   state=s if s in STATES else 'unknown',
                   wait=w if w in WAITS else 'unknown', count=int(n))
              for b,s,w,n in rows],
      counters={k:int(v) if v is not None else None for k,v in zip(NAMES,counters or ())},
      vacuumWorkers=int(vacuum[0]) if vacuum else None)
    if detail:
        result['memoryDetails'] = memory_details(conn)
    return result

def emit(data):
    print('BOB_RAM_DETECTIVE '+json.dumps(data,separators=(',',':'),allow_nan=False),
          flush=True)

def run(end, connect=None, clock=time.time, sleep=time.sleep, output=emit,
        buffer_cache_only=False, memory_once=False, monotonic=time.monotonic):
    if connect is None:
        import psycopg
        def connect():
            return psycopg.connect(os.environ['DATABASE_URL'], connect_timeout=3,
                 application_name='bob_ram_detective', autocommit=True)
    count=0
    try:
        if clock() >= end or (buffer_cache_only and memory_once):
            return
        # One persistent observer connection; no pooling, no reconnection storm.
        with connect() as conn:
            if memory_once:
                if clock() >= end:
                    return
                started = dt.datetime.now(dt.timezone.utc).isoformat()
                began = monotonic()
                result = sample(conn, detail=True)
                activity_end = dt.datetime.now(dt.timezone.utc).isoformat()
                activity_ms = max(0, round((monotonic()-began)*1000))
                if clock() < end:
                    buffer_start = dt.datetime.now(dt.timezone.utc).isoformat()
                    buffer_began = monotonic()
                    buffer = buffer_cache_once(conn)
                    buffer.update(startedAtUtc=buffer_start,
                                  finishedAtUtc=dt.datetime.now(dt.timezone.utc).isoformat(),
                                  elapsedMs=max(0, round((monotonic()-buffer_began)*1000)))
                else:
                    buffer = {'status':'unavailable','reason':'deadline-expired',
                              'scope':'shared-buffer-occupancy-not-resident-memory'}
                revision = os.environ.get('RENDER_GIT_COMMIT','')
                if len(revision) != 40 or any(c not in '0123456789abcdef' for c in revision):
                    revision = None
                result.update(scope='one-shot-sql-memory-not-resident-memory',
                              startedAtUtc=started, activityFinishedAtUtc=activity_end,
                              activityElapsedMs=activity_ms,
                              finishedAtUtc=dt.datetime.now(dt.timezone.utc).isoformat(),
                              elapsedMs=max(0, round((monotonic()-began)*1000)),
                              revision=revision, bufferCache=buffer)
                output(result)
                count = 1
                return
            if buffer_cache_only:
                if clock() < end:
                    detail = buffer_cache_once(conn)
                    output(dict(status=detail['status'], atUtc=dt.datetime.now(dt.timezone.utc).isoformat(),
                                scope='one-shot-buffer-cache', bufferCache=detail))
                    count = 1
                return
            while clock() < end and count < MAX_WINDOW // INTERVAL:
                output(sample(conn, detail=(count % 4 == 0)))
                count += 1
                sleep(max(0,min(INTERVAL,end-clock())))
    except Exception as exc:
        output(dict(status='unavailable',reason=type(exc).__name__,
                    atUtc=dt.datetime.now(dt.timezone.utc).isoformat()))
    finally:
        output(dict(status='finished',samples=count,
                    atUtc=dt.datetime.now(dt.timezone.utc).isoformat()))

def start():
    """No connection unless explicitly enabled with a future UTC deadline."""
    global _started
    end=deadline(os.environ.get('BOB_RAM_DETECTIVE_UNTIL',''),time.time())
    memory_flag = os.environ.get('BOB_RAM_MEMORY_ONCE','')
    buffer_only = os.environ.get('BOB_RAM_BUFFERCACHE_ONCE') == '1'
    memory_once = memory_flag == '1'
    if end is None or memory_flag not in ('','0','1') or (buffer_only and memory_once):
        return False
    with _lock:
        if _started:
            return False
        _started=True
        threading.Thread(target=run,args=(end,),
                         kwargs={'buffer_cache_only':buffer_only, 'memory_once':memory_once},
                         name='bob-ram-detective',
                         daemon=True).start()
    return True
