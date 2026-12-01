"""Private bounded diagnostic journal. Passive, asynchronous, never an order path."""
from collections import deque
import hashlib
import json
import math
from datetime import datetime, timezone
import os
import re
import threading
import time
import uuid
import bob_diagnostics as diag

STAGES = ('input','analysis','analysis-failed','push','push-delivery','paper-input','health','transport')
_QUEUE = deque(maxlen=256)
_OPERATIONS_QUEUE = deque(maxlen=256)
_OPERATIONS_RUNNING = False
_LOCK = threading.Lock()
_PRUNE_LOCK = threading.Lock()
_RUNNING = False
_DATABASE = None
# A newly started Render instance must first allow startup/database work to settle.
# Retention is maintenance, not a prerequisite for diagnostic delivery.
_LAST_PRUNE = time.monotonic()
_PRUNE_INTERVAL_SECONDS = 1800
# Only a confirmed full bounded batch indicates a retention backlog. In that
# case schedule one more identical 500-row pass after 15 minutes, not a larger
# transaction. A no-op, skipped lock or failure keeps the 30-minute cadence.
_PRUNE_CATCHUP_INTERVAL_SECONDS = 900
_PRUNE_NEXT_INTERVAL_SECONDS = _PRUNE_INTERVAL_SECONDS
_PRUNE_TIMEOUT = '5s'
_PRUNE_ADVISORY_LOCK = 'bob-diagnostic-history-prune-v1'
# Live stage telemetry isolated repeated five-second timeouts to the cap delete,
# even after its batch was reduced from 2,000 to 500 rows.  Keep that bounded
# maintenance batch, but avoid rescanning an ordered 60,000-row OFFSET before
# every delete.
_PRUNE_CAP_BATCH_SIZE = 500
_PRUNE_MAX_EVENTS = 60000
# The 5,000-key statement exceeded the unchanged five-second SQL budget
# again on 13 Nov 2026 at 19:32:38 UTC under live contention. Keep the
# unchanged exact 60,000-row ceiling and 500-row delete batch, but reduce
# each independent indexed keyset read to 1,000 IDs. More small reads may
# increase total runtime; this is a targeted mitigation, not an OOM/root-cause
# finding. Never switch to approximate counts or unverified deletion.
_PRUNE_COUNT_CHUNK_SIZE = 1000
_STATS = {'stored':0,'dropped':0,'failures':0,'lastStoredAt':None}


class _PruneStageError(Exception):
    """Sanitized retention failure with the bounded stage that failed."""

    def __init__(self, stage, cause):
        super().__init__(stage)
        self.stage = stage
        self.error_type = type(cause).__name__


SCHEMAS = {
    'transport':diag.shape('outcome','errorType'),
    'input':diag.shape('spot_price_as_of','primary','xaus','fetchedAt',counts=diag.shape('1m','5m','15m','30m','1h','4h')),
    'analysis':diag.shape('timeframe','purpose',result=diag.ANALYSIS),
    'analysis-failed':diag.shape('timeframe','errorType'),
    'push':diag.shape('outcome','eventsCount',events=[diag.shape('kind','outcome','reason','at')]),
    'push-delivery':diag.shape('outcome','httpStatus','direction','signalBarAt','dataAt',
                               'test','synthetic','receiptId','receiptState','generatedAt','analysisRequestedAt',
                               'analysisCompletedAt','providerStartedAt','providerDurationMs',eventKinds=[None]),
    'paper-input':diag.shape('phase','checkedAt',profiles=[diag.shape(
        'profile','outcome','ready','priceFresh','dataAt','barAt')]),
    'health':diag.shape('status','session','sourceAt','sourceAgeSeconds','cycleAt','backgroundAt','evidenceVersion',badCodes=[None],goodCodes=[None]),
}


def init(conn):
    __import__("storage_budget").init(conn)
    # CREATE INDEX IF NOT EXISTS takes a SHARE lock even when the index already
    # exists.  During a rolling start the full init transaction stays open and
    # can therefore block the old instance's diagnostic INSERT.  Established
    # databases only need catalog reads; first-install races retain the
    # original IF NOT EXISTS protection.
    table = conn.execute(
        "SELECT to_regclass('bob_diagnostic_history')").fetchone()
    if not table or table[0] is None:
        conn.execute('''CREATE TABLE IF NOT EXISTS bob_diagnostic_history (
            id TEXT PRIMARY KEY, trace_id TEXT NOT NULL, decision_id TEXT,
            stage TEXT NOT NULL, observed_at DOUBLE PRECISION NOT NULL,
            recorded_at TIMESTAMPTZ NOT NULL DEFAULT now(), build TEXT, payload JSONB NOT NULL)''')
    indexes = (
        ('bob_diagnostic_history_time',
         'CREATE INDEX IF NOT EXISTS bob_diagnostic_history_time ON bob_diagnostic_history(recorded_at DESC)'),
        ('bob_diagnostic_history_stage',
         'CREATE INDEX IF NOT EXISTS bob_diagnostic_history_stage ON bob_diagnostic_history(stage,recorded_at DESC)'),
        ('bob_diagnostic_history_source_window',
         'CREATE INDEX IF NOT EXISTS bob_diagnostic_history_source_window ON bob_diagnostic_history(stage,observed_at)'),
        ('bob_diagnostic_history_trace',
         'CREATE INDEX IF NOT EXISTS bob_diagnostic_history_trace ON bob_diagnostic_history(trace_id,recorded_at)'),
    )
    for name, statement in indexes:
        present = conn.execute('SELECT to_regclass(%s)', (name,)).fetchone()
        if not present or present[0] is None:
            conn.execute(statement)


def configure(database):
    global _DATABASE
    _DATABASE = database


def trace(bundle):
    """Same source snapshot keeps the same trace across services; no settings hashed."""
    source=(bundle or {}).get('spots') or {}
    raw=json.dumps([source.get('spot_price_as_of'),source.get('xaus'),(bundle or {}).get('fetched_at')],sort_keys=True)
    return hashlib.sha256(raw.encode()).hexdigest()[:32]


def validate(event, received_at=None):
    now = time.time() if received_at is None else received_at
    if not isinstance(event,dict) or event.get('stage') not in STAGES:raise ValueError('Invalid stage')
    for key in ('id','traceId'):
        if not re.fullmatch('[a-f0-9]{32}',str(event.get(key,''))):raise ValueError('Invalid identifier')
    decision=event.get('decisionId')
    if decision is not None and not re.fullmatch('[a-f0-9]{32}',str(decision)):raise ValueError('Invalid decision')
    at=event.get('at')
    if type(at) not in (int,float) or not now-86400 <= at <= now+60:raise ValueError('Invalid time')
    build=event.get('build')
    if not re.fullmatch('[a-f0-9]{7,64}',str(build)):build=None
    return {**{k:event.get(k) for k in ('id','traceId','decisionId','stage','at')},'build':build,
            'payload':diag.project(event.get('payload'),SCHEMAS[event['stage']])}


def original_spot(payload, observed_at):
    """An original Gold-API input, fresh AT capture; never a reconstructed tick."""
    if not isinstance(payload,dict) or payload.get('primary')!='Gold-API.com · XAU/USD Spot':
        return None
    from bob_market_store import point
    try:
        return point(dict(symbol='XAU',currency='USD',price=payload.get('xaus'),
                          at=payload.get('spot_price_as_of')),now=observed_at)
    except (ValueError,TypeError,OverflowError):
        return None


def write(conn,event,*,received_at=None):
    global _LAST_PRUNE, _PRUNE_NEXT_INTERVAL_SECONDS
    e=validate(event,received_at)
    conn.execute('''INSERT INTO bob_diagnostic_history(id,trace_id,decision_id,stage,observed_at,build,payload)
        VALUES(%s,%s,%s,%s,%s,%s,%s::jsonb) ON CONFLICT(id) DO NOTHING''',
        (e['id'],e['traceId'],e['decisionId'],e['stage'],e['at'],e['build'],json.dumps(e['payload'],allow_nan=False)))
    if not __import__("operational_journal").enabled():
        __import__("storage_budget").maybe_observe(conn)
    source=original_spot(e['payload'],e['at']) if e['stage']=='input' else None
    if (time.monotonic()-_LAST_PRUNE>=_PRUNE_NEXT_INTERVAL_SECONDS
            and _PRUNE_LOCK.acquire(blocking=False)):
        # Retention maintenance is best-effort. Delivery keeps its short timeout,
        # while the bounded maintenance batch gets a separate finite budget.
        # A savepoint still prevents a timeout from rolling back this event.
        try:
            try:
                with conn.transaction():
                    conn.execute("SET LOCAL statement_timeout='"+_PRUNE_TIMEOUT+"'")
                    from diagnostic_archived_catchup import backup_cutoff
                    cutoff = backup_cutoff(conn)
                    if cutoff is None:
                        raise _PruneStageError('archive-proof', ValueError('Fresh restore required'))
                    removed = prune(conn, archive_cutoff=cutoff)
                # A completed full batch is the only evidence of backlog; keep
                # the 7-day/60k retention policy, 500-row cap and 5s budget.
                _PRUNE_NEXT_INTERVAL_SECONDS = (
                    verified_weekend_catchup_seconds(conn)
                    if type(removed) is int and removed >= _PRUNE_CAP_BATCH_SIZE
                    else _PRUNE_INTERVAL_SECONDS)
                print('BOB_DIAGNOSTIC_PRUNE status=completed removed='+str(removed)+
                      ' nextSeconds='+str(_PRUNE_NEXT_INTERVAL_SECONDS),flush=True)
            except _PruneStageError as exc:
                _PRUNE_NEXT_INTERVAL_SECONDS = _PRUNE_INTERVAL_SECONDS
                print('BOB_DIAGNOSTIC_PRUNE status=deferred stage='+exc.stage+
                      ' error='+exc.error_type,flush=True)
            except Exception as exc:
                _PRUNE_NEXT_INTERVAL_SECONDS = _PRUNE_INTERVAL_SECONDS
                print('BOB_DIAGNOSTIC_PRUNE status=deferred stage=transaction error='+
                      type(exc).__name__,flush=True)
            finally:
                _LAST_PRUNE=time.monotonic()
        finally:
            _PRUNE_LOCK.release()
    if source:
        # The journal is an independent delivery path for the SAME original
        # source observation. Keep this idempotent insert last: the surrounding
        # request transaction can otherwise retain its unique-index lock while
        # the bounded retention sweep runs, blocking the separate spot writer.
        # A conflicting stored price is never overwritten.
        try:
            with conn.transaction():
                conn.execute('''INSERT INTO bob_spot_observations(stream,quote_at,price)
                    VALUES('gold-api-xau-usd-v1',%s,%s) ON CONFLICT DO NOTHING''',source)
        except Exception:
            print('BOB_DIAGNOSTIC_SPOT archive=unavailable',flush=True)


def verified_weekend_catchup_seconds(conn, now=None):
    """Optional quicker *existing* 500-row retention batches on closed weekends.

    Default remains 15 minutes. A fresh independent restore receipt and an
    explicit opt-in are both mandatory. No changed age/60k limits, new deletion
    categories, SQL timeouts, batch sizes, or market-hour load.
    """
    if os.environ.get('BOB_DIAGNOSTIC_WEEKEND_CATCHUP') != '1':
        return _PRUNE_CATCHUP_INTERVAL_SECONDS
    now = time.time() if now is None else now
    try:
        from zoneinfo import ZoneInfo
        clock=datetime.fromtimestamp(now, ZoneInfo('Europe/Zurich'))
        if clock.weekday() not in (5, 6):
            return _PRUNE_CATCHUP_INTERVAL_SECONDS
        from storage_budget import archive_status
        from cold_decision_product_writer import _proof_state
        if _proof_state(archive_status(conn), now) != 'verified-fresh':
            return _PRUNE_CATCHUP_INTERVAL_SECONDS
        return 300
    except Exception:
        # Archive, clock or DB uncertainty can never accelerate deletion.
        return _PRUNE_CATCHUP_INTERVAL_SECONDS


def _bounded_cap_count(conn):
    """Count exactly up to cap + one delete batch in bounded statements.

    Concurrent appends can only make this conservative for one maintenance
    cycle: they cannot make it over-delete.  The advisory lock held by prune()
    prevents another retention worker from deleting between chunks.
    """
    target = _PRUNE_MAX_EVENTS + _PRUNE_CAP_BATCH_SIZE
    total = 0
    after = None
    while total < target:
        limit = min(_PRUNE_COUNT_CHUNK_SIZE, target-total)
        if after is None:
            sql = '''WITH bounded_history_chunk AS MATERIALIZED (
                    SELECT id FROM bob_diagnostic_history
                    ORDER BY id ASC LIMIT %s
                )
                SELECT count(*), max(id) FROM bounded_history_chunk'''
            params = (limit,)
        else:
            sql = '''WITH bounded_history_chunk AS MATERIALIZED (
                    SELECT id FROM bob_diagnostic_history
                    WHERE id > %s ORDER BY id ASC LIMIT %s
                )
                SELECT count(*), max(id) FROM bounded_history_chunk'''
            params = (after, limit)
        counted = conn.execute(sql, params).fetchone()
        chunk = counted[0] if counted and type(counted[0]) is int else -1
        next_after = counted[1] if counted and len(counted) > 1 else None
        if chunk < 0 or chunk > limit:
            raise ValueError('Invalid bounded diagnostic count')
        if chunk == 0:
            break
        if not isinstance(next_after, str) or not next_after or next_after == after:
            raise ValueError('Invalid diagnostic count cursor')
        total += chunk
        after = next_after
        if chunk < limit:
            break
    return total


def prune(conn, archive_cutoff=None):
    # Both scheduled callers supply coverage from the same restored archive.
    if archive_cutoff is not None and (
            not isinstance(archive_cutoff, __import__('diagnostic_archived_catchup').JournalCoverage) or
            archive_cutoff.before.tzinfo is None or
            archive_cutoff.before > datetime.now(timezone.utc)):
        raise ValueError("Invalid archive cutoff")
    # Scanner and push-service share the same journal but run in separate
    # processes, so the in-process mutex above cannot serialize deploy-time
    # retention.  A transaction-scoped, non-blocking PostgreSQL lock makes
    # exactly one service prune while the other keeps delivering diagnostics.
    try:
        locked=conn.execute(
            'SELECT pg_try_advisory_xact_lock(hashtext(%s))',
            (_PRUNE_ADVISORY_LOCK,)).fetchone()
    except Exception as exc:
        raise _PruneStageError('advisory-lock', exc) from exc
    if not locked or locked[0] is not True:
        return 0
    try:
        if archive_cutoff is None:
            old=conn.execute("""DELETE FROM bob_diagnostic_history WHERE id IN
                (SELECT id FROM bob_diagnostic_history
                 WHERE recorded_at < now()-interval '7 days'
                 ORDER BY recorded_at LIMIT 500 FOR UPDATE SKIP LOCKED)""")
        else:
            old=conn.execute("""DELETE FROM bob_diagnostic_history AS victim WHERE id IN
                (SELECT id FROM bob_diagnostic_history
                 WHERE recorded_at < now()-interval '7 days'
                   AND recorded_at < %s
                 ORDER BY recorded_at LIMIT 500 FOR UPDATE SKIP LOCKED)
                 AND encode(sha256(record_send(victim)),'hex') = ANY(%s::text[])""",
                 (archive_cutoff.before, list(archive_cutoff.row_hashes)))
    except Exception as exc:
        raise _PruneStageError('age-delete', exc) from exc
    age_removed=getattr(old,'rowcount',0)
    # Any successful age deletion is retention progress that must commit.
    # Running the independent cap count in the same transaction lets a count
    # timeout roll back even a partial age batch.  Leave the cap check to the
    # next scheduled pass; neither retention limit nor batch size changes.
    if isinstance(age_removed,int) and age_removed > 0:
        return age_removed
    # Journal rows are append-only. Count only enough rows to prove this
    # bounded maintenance batch. Split the exact scan into primary-key keyset
    # chunks so no single count statement has to scan all 60,500 rows under
    # the unchanged statement timeout. No ordered OFFSET scan is reintroduced.
    # The advisory lock serializes maintenance across both services;
    # concurrent writers can only increase the count, never make this
    # over-delete.
    # Raw archives are separate tables and are never touched here.
    try:
        total=_bounded_cap_count(conn)
    except Exception as exc:
        raise _PruneStageError('cap-count', exc) from exc
    excess=max(0,total-_PRUNE_MAX_EVENTS)
    capped=None
    if excess:
        cap_batch=min(_PRUNE_CAP_BATCH_SIZE,excess)
        try:
            if archive_cutoff is None:
                capped=conn.execute('''DELETE FROM bob_diagnostic_history
                    WHERE ctid = ANY(ARRAY(
                        SELECT ctid FROM bob_diagnostic_history
                        ORDER BY recorded_at ASC LIMIT %s))''',
                    (cap_batch,))
            else:
                capped=conn.execute('''DELETE FROM bob_diagnostic_history AS victim
                    WHERE ctid = ANY(ARRAY(
                        SELECT ctid FROM bob_diagnostic_history
                        WHERE recorded_at < %s
                        ORDER BY recorded_at ASC LIMIT %s))
                    AND encode(sha256(record_send(victim)),'hex') = ANY(%s::text[])''',
                    (archive_cutoff.before,cap_batch,list(archive_cutoff.row_hashes)))
        except Exception as exc:
            raise _PruneStageError('cap-delete', exc) from exc
    counts=(age_removed,getattr(capped,'rowcount',0))
    return sum(value for value in counts if isinstance(value,int) and value>0)


def emit(stage,trace_id,payload,decision_id=None,event_id=None):
    """Failure-isolated enqueue; no database/network work in caller."""
    global _RUNNING, _OPERATIONS_RUNNING
    import operational_journal
    operational = stage in operational_journal.STAGES
    queue = _OPERATIONS_QUEUE if operational else _QUEUE
    try:
        event=validate({'id':event_id or uuid.uuid4().hex,'traceId':trace_id,'decisionId':decision_id,
            'stage':stage,'at':time.time(),'build':os.environ.get('RENDER_GIT_COMMIT'),'payload':payload})
        with _LOCK:
            if len(queue)==queue.maxlen:_STATS['dropped']+=1
            queue.append(event)
            running = _OPERATIONS_RUNNING if operational else _RUNNING
            if not running and (_DATABASE or os.environ.get('PUSH_SERVICE_TOKEN')):
                if operational:
                    _OPERATIONS_RUNNING = True
                else:
                    _RUNNING = True
                threading.Thread(target=_sender,args=(operational,),daemon=True,name='bob-diagnostic-history').start()
    except Exception:
        with _LOCK:_STATS['failures']+=1


def _sender(operational=False):
    global _RUNNING, _OPERATIONS_RUNNING
    queue = _OPERATIONS_QUEUE if operational else _QUEUE
    while True:
        with _LOCK:
            if not queue:
                if operational:
                    _OPERATIONS_RUNNING = False
                else:
                    _RUNNING = False
                return
            event=queue[0]
        try:
            import report_window
            import operational_journal
            if _DATABASE and operational_journal.store(event):
                pass
            elif _DATABASE and report_window.active(time.time()):
                report_window.request('journal','POST',event)
            elif _DATABASE:
                with _DATABASE() as conn:
                    conn.execute("SET LOCAL statement_timeout='1500ms'")
                    write(conn,event)
            else:
                from urllib.request import Request,build_opener
                from bob_auth import NoRedirect
                base=os.environ.get('PUSH_SERVICE_URL','').rstrip('/')
                if not base.startswith(('https://','http://')):base='http://'+base
                req=Request(base+'/diagnostic-history',data=json.dumps(event).encode(),method='POST',
                    headers={'Content-Type':'application/json','X-Bob-Push-Token':os.environ.get('PUSH_SERVICE_TOKEN','')})
                with build_opener(NoRedirect()).open(req,timeout=5) as response:
                    if json.loads(response.read(1024)).get('ok') is not True:raise ValueError('No acknowledgement')
            with _LOCK:
                if queue and queue[0]['id']==event['id']:queue.popleft()
                _STATS['stored']+=1;_STATS['lastStoredAt']=time.time()
        except Exception:
            with _LOCK:_STATS['failures']+=1
            time.sleep(10)


def status():
    with _LOCK:return {**_STATS,'queued':len(_QUEUE)+len(_OPERATIONS_QUEUE),'running':_RUNNING or _OPERATIONS_RUNNING,'scope':'process-local-delivery-counters'}


def _recent_original_success(value, now=None, freshness_seconds=650):
    """Validate original post-work clock, never a mere poll/heartbeat time.

    Accept UTC-aware ISO 8601, Unix seconds or Unix milliseconds, not booleans,
    local/naive strings, futures, wall-time estimates or stale observations.
    """
    now = time.time() if now is None else now
    if type(now) not in (int, float) or not math.isfinite(now):
        return False
    if type(value) in (int, float) and math.isfinite(value):
        observed = float(value)
        if observed > 1e11:
            observed /= 1000
    elif isinstance(value, str) and len(value) <= 48:
        try:
            parsed = datetime.fromisoformat(value.replace('Z', '+00:00'))
            if parsed.tzinfo is None:
                return False
            observed = parsed.timestamp()
        except (TypeError, ValueError, OverflowError):
            return False
    else:
        return False
    return 0 <= now - observed <= freshness_seconds


def health(health):
    """Archive only explicit successful source cycles, not 'running' or pause.

    Legacy health event goodCodes lacked cycle proof. evidenceVersion=2
    distinguishes reliable followups and prevents old weekend status samples
    from being back-labelled as independently verified repair outcomes.
    """
    import bob_self_healing
    import background_push
    bad = bob_self_healing.classify(health)
    good = []
    collection = health.get('automaticCollection') or {}
    bg = health.get('fibonacciMonitor') or {}
    research = health.get('strategyResearch') or {}
    session = background_push.degiro_session()
    feed = collection.get('cfdFeed') or {}
    now = time.time()
    # An active collection thread is no proof that a cycle completed.
    if (session != 'weekend' and collection.get('enabled')
            and collection.get('running')
            and collection.get('state') in ('ready', 'estimating', 'collecting')
            and _recent_original_success(collection.get('lastCycleAt'), now)):
        good.append('market-worker-stopped')
        # A source quote is different from a completed worker evaluation.
        # Never mark missing market data recovered from thread liveness alone.
        if ('market-feed-not-current' not in bad
                and feed.get('state') == 'current'
                and _recent_original_success(feed.get('sourceAt'), now, 120)
                and _recent_original_success(feed.get('successfulAt'), now, 120)):
            good.append('market-feed-not-current')
    if (bg.get('configured') and bg.get('status') in ('active', 'idle')
            and 'background-not-current' not in bad
            and _recent_original_success(bg.get('lastSuccessAt'), now)):
        good += ['background-worker-stopped', 'background-not-current']
    if (research.get('enabled') and research.get('running')
            and research.get('phase') not in ('retry', 'starting', 'unconfigured', 'paused')
            and _recent_original_success(research.get('lastSuccessAt'), now)):
        good.append('research-worker-stopped')
    for code,state in (health.get('auxiliaryWorkers') or {}).items():
        if not isinstance(state, dict):
            continue
        if (code in bob_self_healing.WORKERS and state.get('running')
                and state.get('state') not in
                ('unavailable', 'error', 'stale', 'starting', 'paused', 'closed')
                and _recent_original_success(state.get('successfulAt'), now)
                and (code != 'comparison-worker-stopped'
                     or state.get('archiveStatus') == 'loaded')):
            good.append(code)
    supervision = health.get('repairSupervision') or {}
    if (supervision.get('state') == 'ok' and supervision.get('running')
            and type(supervision.get('lastCompletedAgeSeconds')) in (int, float)
            and math.isfinite(supervision['lastCompletedAgeSeconds'])
            and 0 <= supervision['lastCompletedAgeSeconds'] <= 150):
        good.append('repair-watch-stalled')
    emit('health', uuid.uuid4().hex, {
        'status': health.get('status'),
        'session': session,
        'sourceAt': feed.get('lastCheckedAt'),
        'sourceAgeSeconds': feed.get('sourceAgeSeconds'),
        'cycleAt': collection.get('lastCycleAt'),
        'backgroundAt': bg.get('lastSuccessAt'),
        'evidenceVersion': 2,
        'badCodes': bad,
        'goodCodes': [code for code in good if code not in bad],
    })

def report(conn):
    with conn.transaction():
        return _report(conn)


def _report(conn):
    # Every SCHEMAS stage must be read, not only stored. Especially a
    # provider-accepted push is not handset-delivered, and a paper worker's
    # captured input is not a real product fill. Bounded 20 rows per stage,
    # explicitly within seven days even when best-effort pruning is delayed.
    rows=conn.execute("""SELECT h.id,h.trace_id,h.decision_id,h.stage,h.observed_at,h.build,h.payload,extract(epoch FROM h.recorded_at)::double precision
        FROM (VALUES ('input'),('analysis'),('analysis-failed'),('push'),
                     ('push-delivery'),('paper-input'),('health'),('transport')) stages(stage)
        CROSS JOIN LATERAL (SELECT * FROM bob_diagnostic_history WHERE stage=stages.stage
            AND recorded_at >= now()-interval '7 days'
            ORDER BY recorded_at DESC LIMIT 20) h ORDER BY h.recorded_at DESC""").fetchall()
    events=[dict(id=r[0],traceId=r[1],decisionId=r[2],stage=r[3],observedAt=r[4],build=r[5],_received=r[7],payload=diag.project(__import__('cold_analysis').resolve(conn,r[6],(r[0],r[3],r[4],r[5])),SCHEMAS[r[3]])) for r in rows]
    import operational_journal
    if operational_journal.enabled():
        repairs = __import__('operations_ledger').legacy_health(conn)
    else:
        repairs=conn.execute('''SELECT e.code,e.kind,e.event_at,
            count(*) FILTER (WHERE h.payload->>'evidenceVersion'='2' AND h.payload->'goodCodes' ? e.code),
            count(*) FILTER (WHERE h.payload->'badCodes' ? e.code),
            max(h.observed_at),min(h.observed_at),
            (SELECT count(*) FROM bob_self_heal_events again WHERE again.code=e.code
                AND again.kind='detected' AND again.event_at>e.event_at)
            FROM (SELECT code,kind,event_at FROM bob_self_heal_events
                  WHERE kind IN ('repair-verified','recovered') AND event_at>now()-interval '7 days'
                  ORDER BY event_at DESC LIMIT 20) e
            LEFT JOIN bob_diagnostic_history h ON h.stage='health' AND h.observed_at>extract(epoch FROM e.event_at)
              AND (h.payload->'goodCodes' ? e.code OR h.payload->'badCodes' ? e.code)
            GROUP BY e.code,e.kind,e.event_at ORDER BY e.event_at DESC''').fetchall()
    if operational_journal.enabled():
        events, repairs = operational_journal.merge(events, repairs)
    for event in events:
        event.pop("_received", None)
    followups=[]
    for code,kind,at,good,bad,last,first,recorded_recurrences in repairs:
        state=('recurred' if bad or recorded_recurrences else 'observed-stable' if good>=2 and last-first>=300 and time.time()-last<=120
               else 'pending-or-stale')
        followups.append(dict(code=code,recoveryKind=kind,recoveredAt=at.isoformat(),goodChecks=good,
                              badChecks=bad,recordedRecurrences=recorded_recurrences,lastCheckAt=last,state=state))
    from diagnostic_state_compare import compare as compare_health_snapshots
    from diagnostic_health_cadence import assess as assess_health_cadence
    comparison = compare_health_snapshots(events)
    cadence = assess_health_cadence(events)
    # The full journal is often response-size truncated. Preserve a tiny
    # aggregate with no identities, trace IDs, dates or raw payload data.
    # Counts are 0..20 per stage: a zero is NOT evidence of no sends/fills.
    sample_counts = {stage: sum(item['stage'] == stage for item in events)
                     for stage in STAGES}
    stage_coverage = {
        'status': 'observed' if events else 'warming',
        'readOnly': True, 'realOrders': False,
        'totalSampled': len(events), 'limitPerStage': 20,
        'counts': sample_counts,
        'handsetDeliveryVerified': False,
        'paperExecutionVerified': False,
        'scope': 'last-twenty-per-stage-seven-day-best-effort-journal',
        'note': 'Missing captures, older events and asynchronous drops are not '
                'proof that no push was sent or that no simulation ran.',
    }
    return {'status':'observed' if events else 'warming','retentionDays':7,'maxEvents':60000,
            'events':events,'reportLimitPerStage':20,'repairFollowups':followups,'delivery':status(),
            'stateComparison':comparison['stateComparison'],
            'deploymentComparison':comparison['deploymentComparison'],
            'healthCadence':cadence,
            'stageCoverage':stage_coverage,
            'comparisonScope':comparison['limitations'],
            'scope':'sampled-server-observations-not-proof-of-causality-or-handset-delivery',
            'note':'No historical backfill. Unflushed queue entries may be lost on process termination. No observations means unverified.'}
