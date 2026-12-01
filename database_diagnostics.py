"""Fixed, private PostgreSQL metadata probes; never accepts user SQL.

Called inside the existing authenticated read-only storage report. No original
payloads, query text, credentials, client addresses, mutations or ANALYZE.
"""
import re
import math
import time
import os

TABLES = ('bob_diagnostic_history', 'bob_candle_evidence', 'bob_candle_checkpoints',
          'bob_termux_maintenance')
TABLE_METRICS = ('estimatedLiveRows', 'estimatedDeadRows', 'lastAnalyzeAt',
                 'lastAutoanalyzeAt', 'lastAutovacuumAt', 'changesSinceAnalyze',
                 'insertsSinceVacuum', 'sequentialScans', 'indexScans',
                 'vacuumCount', 'autovacuumCount', 'tupleUpdates', 'hotUpdates')
ACTIVITY_METRICS = ('sessions', 'active', 'waitingOnLock', 'idleInTransaction',
                    'waitingOnIO', 'idleInTransactionAborted', 'visibilityUnknown',
                    'oldestActiveSeconds', 'oldestTransactionSeconds')
CACHE_METRICS = ('sharedBuffersConfiguredBytes', 'workMemConfiguredBytes',
                 'maintenanceWorkMemConfiguredBytes', 'tempBuffersConfiguredBytes',
                 'autovacuumWorkMemEffectiveBytes', 'autovacuumWorkMemInherited',
                 'maxConnections', 'maxParallelWorkersPerGather', 'autovacuumMaxWorkers',
                 'hashMemMultiplier', 'blockSizeBytes', 'effectiveCacheSizePlannerBytes',
                 'blocksHit', 'blocksRead', 'tempBytes', 'tempFiles',
                 'transactionsCommitted', 'transactionsRolledBack',
                 'tuplesInserted', 'tuplesUpdated', 'tuplesDeleted', 'statsResetAt')
NODES = frozenset(('Aggregate', 'Limit', 'Seq Scan', 'Index Scan',
                  'Index Only Scan', 'Bitmap Heap Scan', 'Bitmap Index Scan',
                  'Gather', 'Gather Merge', 'Sort', 'Result', 'Subquery Scan'))


def number(value):
    return value if type(value) in (int, float) and math.isfinite(value) and 0 <= value <= 10**15 else None


def project(data):
    data = data if type(data) is dict else {}
    out = {'status': data.get('status') if data.get('status') in
           ('observed', 'unavailable', 'read-only-required') else 'unavailable',
           'readOnly': True, 'observedAt': number(data.get('observedAt')),
           'scope': 'fixed-metadata-and-estimated-plan-not-query-execution',
           'tables': [], 'activity': {}, 'capCountPlan': []}
    tables = data.get('tables') if type(data.get('tables')) is list else []
    for row in tables[:len(TABLES)]:
        if type(row) is dict and row.get('table') in TABLES:
            out['tables'].append({'table': row['table'], **{key: number(row.get(key))
                for key in TABLE_METRICS}})
    # Only an allowlisted boolean from the process producing the report.
    # No assumption about the environment of any other Render service.
    flag = data.get('termuxScalarHeartbeatEnabled')
    out['termuxScalarHeartbeatEnabled'] = flag if type(flag) is bool else None
    out['termuxScalarHeartbeatScope'] = 'report-producer-process-only'
    # Only local Bob relation identifiers and aggregate catalog counters.
    out['recentToastMaintenance'] = []
    rows = data.get('recentToastMaintenance')
    for row in rows[:12] if isinstance(rows, list) else ():
        if (isinstance(row, dict) and isinstance(row.get('table'), str)
                and re.fullmatch(r'bob_[a-z0-9_]{1,59}', row['table'])
                and isinstance(row.get('toast'), str)
                and re.fullmatch(r'pg_toast_[0-9]{1,10}', row['toast'])):
            out['recentToastMaintenance'].append({
                'table': row['table'], 'toast': row['toast'],
                **{k: number(row.get(k)) for k in (
                    'lastAutovacuumAt','vacuumCount','chunksInserted','chunksDeleted')}})
    out['sourceWriteCounters'] = [
        {'table': row['table'], 'chunksInserted': number(row.get('chunksInserted')),
         'chunksDeleted': number(row.get('chunksDeleted'))}
        for row in (data.get('sourceWriteCounters') or [])[:3]
        if isinstance(row, dict) and row.get('table') in
           ('bob_source_reliability', 'bob_source_state', 'bob_source_hour_history')
    ] if isinstance(data.get('sourceWriteCounters'), list) else []
    activity = data.get('activity') if type(data.get('activity')) is dict else {}
    out['activity'] = {key: number(activity.get(key)) for key in
                       ACTIVITY_METRICS}
    cache = data.get('cache') if type(data.get('cache')) is dict else {}
    cache_status = 'observed' if cache.get('status') == 'observed' else 'unavailable'
    out['cache'] = {'status': cache_status,
        'scope': 'configured-limits-and-cumulative-database-counters-not-resident-memory',
        **{key: number(cache.get(key)) if cache_status == 'observed' else None
           for key in CACHE_METRICS}}
    # A numeric inheritance flag is either 0, 1 or unknown. Planner cache size
    # is an estimate, not an allocation; no resident-memory conclusion follows.
    if out['cache']['autovacuumWorkMemInherited'] not in (0, 1):
        out['cache']['autovacuumWorkMemInherited'] = None
    plans = data.get('capCountPlan') if type(data.get('capCountPlan')) is list else []
    for node in plans[:12]:
        if type(node) is dict and node.get('node') in NODES:
            out['capCountPlan'].append({'node': node['node'],
                'estimatedRows': number(node.get('estimatedRows')),
                'estimatedCost': number(node.get('estimatedCost'))})
    return out


def report(conn):
    result = {'status': 'unavailable', 'observedAt': None}
    try:
        with conn.transaction():
            if conn.execute('SHOW transaction_read_only').fetchone()[0] != 'on':
                return project({'status': 'read-only-required'})
            previous = conn.execute('SHOW statement_timeout').fetchone()[0]
            conn.execute("SET LOCAL statement_timeout='750ms'")
            rows = conn.execute('''SELECT relname,n_live_tup,n_dead_tup,
                extract(epoch FROM last_analyze),extract(epoch FROM last_autoanalyze),
                extract(epoch FROM last_autovacuum),n_mod_since_analyze,
                n_ins_since_vacuum,seq_scan,idx_scan,vacuum_count,autovacuum_count,
                n_tup_upd,n_tup_hot_upd
                FROM pg_stat_user_tables
                WHERE schemaname=current_schema() AND relname=ANY(%s::text[])
                ORDER BY relname LIMIT %s''', (list(TABLES),len(TABLES))).fetchall()
            activity = conn.execute('''SELECT count(*),
                count(*) FILTER (WHERE state='active'),
                count(*) FILTER (WHERE wait_event_type='Lock'),
                count(*) FILTER (WHERE state='idle in transaction'),
                count(*) FILTER (WHERE wait_event_type='IO'),
                count(*) FILTER (WHERE state='idle in transaction (aborted)'),
                count(*) FILTER (WHERE state IS NULL),
                max(GREATEST(0,extract(epoch FROM clock_timestamp()-query_start)))
                    FILTER (WHERE state='active'),
                max(GREATEST(0,extract(epoch FROM clock_timestamp()-xact_start)))
                    FILTER (WHERE xact_start IS NOT NULL)
                FROM pg_stat_activity WHERE datid=(
                    SELECT oid FROM pg_database WHERE datname=current_database())
                    AND pid<>pg_backend_pid()''').fetchone()
            # Same bounded count as retention; EXPLAIN never executes the count.
            from diagnostic_history import _PRUNE_MAX_EVENTS, _PRUNE_CAP_BATCH_SIZE
            plan = conn.execute('''EXPLAIN (FORMAT JSON)
                SELECT count(*) FROM (SELECT 1 FROM bob_diagnostic_history
                LIMIT %s) AS bounded_history''',
                (_PRUNE_MAX_EVENTS + _PRUNE_CAP_BATCH_SIZE,)).fetchone()[0]
            nodes, pending = [], [plan[0]['Plan']]
            while pending and len(nodes) < 12:
                node = pending.pop(0)
                nodes.append({'node': node.get('Node Type'),
                    'estimatedRows': node.get('Plan Rows'), 'estimatedCost': node.get('Total Cost')})
                pending.extend(node.get('Plans', [])[:12])
            # Cumulative counters are not rates or reclaimable-byte estimates.
            # NULL ages mean no visible matching session; unknown state counts
            # disclose restricted pg_stat_activity visibility.
            result.update(status='observed', observedAt=time.time(),
                termuxScalarHeartbeatEnabled=os.environ.get('BOB_TERMUX_SCALAR_HEARTBEAT') == '1', tables=[{
                'table': row[0], **{key: float(value) if value is not None else None
                                   for key, value in zip(TABLE_METRICS, row[1:])}}
                for row in rows], activity={key: float(value) if value is not None else None
                    for key, value in zip(ACTIVITY_METRICS, activity)}, capCountPlan=nodes)
            # Isolate this optional bounded query so unsupported metadata or
            # timeout does not invalidate the existing activity observation.
            try:
                with conn.transaction():
                    cache = conn.execute("""SELECT
                        pg_size_bytes(current_setting('shared_buffers')),
                        pg_size_bytes(current_setting('work_mem')),
                        pg_size_bytes(current_setting('maintenance_work_mem')),
                        pg_size_bytes(current_setting('temp_buffers')),
                        CASE WHEN pg_size_bytes(current_setting('autovacuum_work_mem')) < 0
                            THEN pg_size_bytes(current_setting('maintenance_work_mem'))
                            ELSE pg_size_bytes(current_setting('autovacuum_work_mem')) END,
                        CASE WHEN pg_size_bytes(current_setting('autovacuum_work_mem')) < 0
                            THEN 1 ELSE 0 END,
                        current_setting('max_connections')::bigint,
                        current_setting('max_parallel_workers_per_gather')::bigint,
                        current_setting('autovacuum_max_workers')::bigint,
                        current_setting('hash_mem_multiplier')::double precision,
                        current_setting('block_size')::bigint,
                        pg_size_bytes(current_setting('effective_cache_size')),
                        blks_hit,blks_read,temp_bytes,temp_files,xact_commit,xact_rollback,
                        tup_inserted,tup_updated,tup_deleted,extract(epoch FROM stats_reset)
                        FROM pg_stat_database WHERE datname=current_database()""").fetchone()
                    if cache is not None:
                        result['cache'] = {'status': 'observed', **{
                            key: float(value) if value is not None else None
                            for key, value in zip(CACHE_METRICS, cache)}}
            except Exception:
                result['cache'] = {'status': 'unavailable'}
            try:
                with conn.transaction():
                    maintenance = conn.execute("""SELECT parent.relname, t.relname,
                        extract(epoch FROM t.last_autovacuum), t.autovacuum_count,
                        t.n_tup_ins, t.n_tup_del
                        FROM pg_stat_all_tables t
                        JOIN pg_class parent ON parent.reltoastrelid=t.relid
                        WHERE t.schemaname='pg_toast' AND t.last_autovacuum IS NOT NULL
                          AND parent.relnamespace=current_schema()::regnamespace
                          AND parent.relname ~ '^bob_[a-z0-9_]+$'
                        ORDER BY t.last_autovacuum DESC, parent.relname LIMIT 12""").fetchall()
                    result['recentToastMaintenance'] = [
                        dict(table=name, toast=toast, lastAutovacuumAt=float(at),
                             vacuumCount=count, chunksInserted=inserted, chunksDeleted=deleted)
                        for name,toast,at,count,inserted,deleted in maintenance]
            except Exception:
                pass  # Optional catalog visibility must not invalidate the base report.
            try:
                with conn.transaction():
                    rows = conn.execute("""SELECT p.relname,t.n_tup_ins,t.n_tup_del
                        FROM pg_class p JOIN pg_stat_all_tables t ON p.reltoastrelid=t.relid
                        WHERE p.relnamespace=current_schema()::regnamespace AND p.relname IN
                        ('bob_source_reliability','bob_source_state','bob_source_hour_history')""").fetchall()
                    result['sourceWriteCounters'] = [
                        dict(table=name,chunksInserted=ins,chunksDeleted=deleted)
                        for name,ins,deleted in rows]
            except Exception:
                pass
            conn.execute("SELECT set_config('statement_timeout',%s,true)", (previous,))
    except Exception:
        # Savepoint rollback restores the caller's timeout and transaction.
        # Do not expose SQL, exception messages, endpoints or credentials.
        return project({'status': 'unavailable'})
    return project(result)
