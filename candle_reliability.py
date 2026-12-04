"""Source-separated candle checkpoints and observed reliability, never trading rules."""
import copy
import hashlib
import json
import math
import os
import threading
import time
import source_availability
import source_reliability_store
from urllib.request import Request, build_opener
from bob_auth import NoRedirect

FRAMES = {'1m':1,'5m':5,'15m':15,'30m':30,'1h':60,'4h':240}
SOURCES = {'biquote':'biquote · XAU/USD Broker/MT5','xaus':'XAUS · datierte XAU/USD-Historie'}
KEYS = {f'{source}/{tf}' for source in SOURCES for tf in FRAMES}
_LOCK = threading.RLock()
_THREAD = None
_ROWS = {}
_CHECKS = {}
_STATS = {}
_SAVED = {}
_CONFIRMED_ROWS = {}
_EVIDENCE_SCAN = {}
_STORAGE = {'state':'starting','lastSavedAt':None,'restoredSeries':0}
_STARTED = time.time()
_BATCH_SUPPORTED = False
_PENDING_STATS = None
_LAST_STATS_ACK = None


def _safe_failure(stage, key, row_count, began, exc, batch=None):
    """Bounded fields only: no URLs, credentials, candle rows or error messages."""
    stage = stage if stage in ('evidence', 'checkpoint', 'series', 'statistics') else 'unknown'
    key = key if key in KEYS or key == 'statistics' else 'unknown'
    count = row_count if type(row_count) is int and 0 <= row_count <= 2000 else 0
    ms = max(0, min(60000, int((time.perf_counter() - began) * 1000)))
    http = getattr(exc, 'code', None)
    http = str(http) if type(http) is int and 400 <= http <= 599 else 'none'
    extra = (' batch=' + str(batch)) if type(batch) is int and 0 <= batch <= 16 else ''
    print('BOB_CANDLE_FAILURE stage=' + stage + ' key=' + key +
          ' rows=' + str(count) + ' elapsedMs=' + str(ms) +
          ' http=' + http + ' error=' + type(exc).__name__ + extra,
          flush=True)


def validated(key, rows, now=None):
    now = time.time() if now is None else now
    if key not in KEYS or not isinstance(rows,list) or len(rows)>2000:
        raise ValueError('Invalid candle checkpoint')
    source,tf = key.split('/')
    step = FRAMES[tf]*60000
    out=[]
    previous=0
    for b in rows:
        ts=b.get('openTime') if isinstance(b,dict) else None
        if (type(ts) not in (int,float) or not math.isfinite(ts) or ts<=previous or ts%step
            or ts+step>now*1000 or b.get('isOpen') or b.get('providerIsOpen')
            or b.get('estimated') or b.get('instrument')!='XAU/USD'
            or b.get('source')!=SOURCES[source]):
            raise ValueError('Invalid candle provenance')
        prices=[b.get(k) for k in ('open','high','low','close')]
        if any(type(p) not in (int,float) or not math.isfinite(p) or p<=0 for p in prices):
            raise ValueError('Invalid OHLC')
        o,h,l,c=prices
        if l>min(o,c) or h<max(o,c):raise ValueError('Invalid OHLC bounds')
        out.append(dict(openTime=ts,open=o,high=h,low=l,close=c,isOpen=False,
                        providerIsOpen=False,instrument='XAU/USD',source=SOURCES[source]))
        previous=ts
    return out


def observe(source, tf, rows=None, error=None):
    """Memory only in the price path. Database/network work is asynchronous."""
    key=f'{source}/{tf}'
    if key not in KEYS:return
    now=time.time()
    with _LOCK:
        _CHECKS[key]={'checkedAt':now,'error':error}
        if rows is not None:
            try:
                closed=[b for b in rows if not b.get('isOpen') and not b.get('providerIsOpen')
                        and b.get('openTime',now*1000)+FRAMES[tf]*60000<=now*1000]
                clean=validated(key,closed[-2000:],now)
            except (ValueError,TypeError,KeyError):
                _CHECKS[key]['error']='incomplete'
                return
            if clean:
                old=_ROWS.get(key,[])
                if not old or clean[-1]['openTime']>=old[-1]['openTime']:
                    # Identical rolling source snapshots need no new history
                    # allocation. Compare ALL canonical candle fields so a
                    # same-clock issuer correction is still published.
                    if len(old)>=len(clean) and old[-len(clean):]==clean:
                        return
                    # Copy-on-write: every published snapshot is immutable to
                    # readers. Older rows are safe to share until replaced.
                    older=[b for b in old if b['openTime']<clean[0]['openTime']]
                    _ROWS[key]=(older+clean)[-2000:]
            else:_CHECKS[key]['error']='incomplete'


def classify(rows, tf, now):
    # Reuse the actual analysis integrity rules, including instrument/OHLC checks.
    from market_review import frame_health
    confirmed=[b for b in rows if not b.get('providerIsOpen')]
    state=frame_health(confirmed,tf,now*1000)['state']
    return {'ok':'current','missing':'unavailable','stale':'stale'}.get(state,'incomplete')


def transition(old,state,now,source_at=None):
    """Count only observed intervals; restart/monitor gaps are explicitly unknown."""
    row=copy.deepcopy(old) if old else dict(incidents=0,badSeconds=0,unknownSeconds=0,
        longestObservedSeconds=0,currentObservedSeconds=0,events=[],since=now)
    previous=row.get('state','unknown')
    if old and now <= old.get('checkedAt', now):
        return row
    source_availability.record(row, previous, row.get('checkedAt', now), now)
    delta=max(0,now-row.get('checkedAt',now))
    if delta>90:
        row['unknownSeconds']+=delta
    elif previous in ('unavailable','stale','incomplete'):
        row['badSeconds']+=delta
        row['currentObservedSeconds']+=delta
        row['longestObservedSeconds']=max(row['longestObservedSeconds'],row['currentObservedSeconds'])
    bad=state in ('unavailable','stale','incomplete')
    if bad and previous not in ('unavailable','stale','incomplete'):
        row['incidents']+=1
        row['currentObservedSeconds']=0
    if state!=previous:
        row['events']=(row['events']+[{'at':now,'state':state,'from':previous}])[-20:]
    if not bad:row['currentObservedSeconds']=0
    row.update(state=state,checkedAt=now,sourceAt=source_at)
    return row


def init(conn):
    import candle_original_delivery
    candle_original_delivery.init(conn)
    conn.execute("""CREATE TABLE IF NOT EXISTS bob_candle_evidence (
        source_key TEXT NOT NULL, open_time BIGINT NOT NULL,
        fingerprint TEXT NOT NULL, payload JSONB NOT NULL,
        recorded_at TIMESTAMPTZ NOT NULL DEFAULT now(),
        PRIMARY KEY(source_key,open_time,fingerprint))""")
    conn.execute('''CREATE TABLE IF NOT EXISTS bob_candle_checkpoints (
        key TEXT PRIMARY KEY, latest DOUBLE PRECISION NOT NULL,
        payload JSONB NOT NULL, saved_at TIMESTAMPTZ NOT NULL DEFAULT now())''')
    conn.execute('''CREATE TABLE IF NOT EXISTS bob_source_reliability (
        id INTEGER PRIMARY KEY CHECK (id=1), owner_started DOUBLE PRECISION NOT NULL DEFAULT 0, payload JSONB NOT NULL,
        saved_at TIMESTAMPTZ NOT NULL DEFAULT now())''')
    source_reliability_store.init(conn)


def _read_ema_prefix(conn, key, rows, *, research=False):
    # biquote's H1/H4 rolling windows end at 168/180 closed bars. Only look
    # up an older prefix when restoring a short checkpoint from those feeds.
    target = 572 if research else 200
    allowed = ('biquote/1h',) if research else ('biquote/1h', 'biquote/4h')
    if key not in allowed or not 0 < len(rows) < target:
        return rows
    needed = target - len(rows)
    # The primary key starts with (source_key, open_time). Read one extra
    # revision to verify uniqueness at the cut-off, without a large scan.
    import psycopg
    try:
        with conn.transaction():
            records = conn.execute("""SELECT open_time,payload FROM bob_candle_evidence
                WHERE source_key=%s AND open_time<%s
                ORDER BY open_time DESC,fingerprint DESC LIMIT %s""",
                (key, rows[0]['openTime'], needed + 1)).fetchall()
    except psycopg.Error as exc:
        print(f'BOB_CANDLE_PREFIX key={key} unavailable={type(exc).__name__}', flush=True)
        return rows

    prefix = []
    for i, (clock, bar) in enumerate(records[:needed]):
        # Stop at an ambiguous correction. Never pick a revision arbitrarily.
        if i + 1 < len(records) and records[i + 1][0] == clock:
            break
        if not isinstance(bar, dict) or bar.get('openTime') != clock:
            break
        prefix.append(bar)
    try:
        original = validated(key, list(reversed(prefix)))
    except (TypeError, ValueError, KeyError):
        return rows
    if original:
        print(f'BOB_CANDLE_PREFIX key={key} restored={len(original)}', flush=True)
    return original + rows


def statistics_input(payload):
    data=payload.get('statistics')
    if not isinstance(data,dict) or len(json.dumps(data))>300000:raise ValueError('Invalid statistics')
    owner=payload.get('ownerStartedAt')
    if type(owner) not in (int,float) or not math.isfinite(owner) or not 0<owner<=time.time()+5:
        raise ValueError('Invalid monitor identity')
    return owner, data


def apply_statistics(saved, payload, data):
    changes = {}
    accepted = 0
    allowed=KEYS|{'analysis/'+tf for tf in FRAMES}|{'spot/Gold-API'}
    prior = payload.get('previousObservation')
    observations = [data] if prior is None else [prior, data]
    for observation in observations:
        if not isinstance(observation, dict) or len(observation) > len(allowed):
            raise ValueError('Invalid observation batch')
        for key,row in observation.items():
            if key not in allowed or not isinstance(row,dict):raise ValueError('Invalid monitor key')
            state=row.get('state');at=row.get('checkedAt')
            if state not in ('current','stale','unavailable','incomplete','paused','unknown') or type(at) not in (int,float) or not math.isfinite(at) or not 0<=time.time()-at<=180:
                raise ValueError('Invalid observation')
            if at>saved.get(key,{}).get('checkedAt',0):
                saved[key]=transition(saved.get(key),state,at,row.get('sourceAt'))
                changes[key] = saved[key]
                accepted += 1
    return changes, accepted


def handle(conn,action,payload):
    if action=='read':
        key=payload.get('key')
        if payload.get('purpose') == 'hourly-gap-research':
            # Reuse the existing authenticated checkpoint read path. A
            # bounded exact-clock query only; no retention or candle writes.
            from offline_bob_hour_archive import recover_original_hours
            return recover_original_hours(conn, key, payload.get('missingClocks'),
                                          now_ms=int(time.time()*1000))
        if key=='statistics':
            return {'statistics':source_reliability_store.read(conn)}
        if key not in KEYS:raise ValueError('Invalid checkpoint key')
        row=conn.execute('SELECT payload FROM bob_candle_checkpoints WHERE key=%s',(key,)).fetchone()
        research = payload.get('purpose') == 'hourly-research'
        if research and key != 'biquote/1h':
            raise ValueError('Invalid research checkpoint key')
        return {'rows':_read_ema_prefix(conn, key, row[0], research=research) if row else []}
    if action!='write':raise ValueError('Invalid checkpoint action')
    key=payload.get('key')
    if key=='statistics':
        owner,data=statistics_input(payload)
        conn.execute("INSERT INTO bob_source_reliability(id,payload) VALUES(1,'{}'::jsonb) ON CONFLICT DO NOTHING")
        old_owner, split = conn.execute('SELECT owner_started,split FROM bob_source_reliability WHERE id=1 FOR UPDATE').fetchone()
        saved = source_reliability_store.read(conn)
        original = saved.copy()
        if owner<old_owner:return {'ok':True,'statistics':saved}
        changes,accepted=apply_statistics(saved, payload, data)
        # Enable only after the pool of pre-migration writers has drained.
        # The stored flag makes the selected format persistent across restarts.
        if not split and os.environ.get('BOB_SOURCE_ROWS_ENABLE') == '1':
            source_reliability_store.write_changes(conn, {}, saved)
            conn.execute('UPDATE bob_source_reliability SET split=true,owner_started=%s,saved_at=now() WHERE id=1', (owner,))
            split = True
        elif split:
            source_reliability_store.write_changes(conn, original, changes)
            if owner != old_owner:
                conn.execute('UPDATE bob_source_reliability SET owner_started=%s WHERE id=1', (owner,))
        elif changes or owner != old_owner:
            conn.execute('UPDATE bob_source_reliability SET payload=%s::jsonb,owner_started=%s,saved_at=now() WHERE id=1',
                         (json.dumps(saved,allow_nan=False),owner))
        return {'ok':True,'statistics':saved,'acceptsObservationPair':True,
                'sourceLayout':'per-source' if split else 'legacy', 'acceptedObservations':accepted}
    else:
        rows=validated(key,payload.get('rows'))
        if not rows:raise ValueError('Empty checkpoint')
        # Preserve every new/corrected revision before replacing the rolling
        # checkpoint. A committed checkpoint is also transactional evidence that
        # its rows passed the archive write. Re-probing all 1200+ unchanged clocks
        # on every advancing snapshot caused dozens of individually bounded SQL
        # statements to exceed the scanner's five-second HTTP budget. Probe new,
        # corrected and retired rows immediately, plus one bounded rolling slice
        # of unchanged rows for legacy-installation backfill. The NOT EXISTS check
        # remains the concurrency fence; evidence and checkpoint writes still
        # share the caller's transaction.
        lookup_started = time.perf_counter()
        lookup_phase='checkpoint'
        try:
            checkpoint=conn.execute(
                'SELECT payload FROM bob_candle_checkpoints WHERE key=%s',
                (key,)).fetchone()
            previous_rows=checkpoint[0] if checkpoint else []
            previous={row['openTime']:row for row in previous_rows}
            incoming={row['openTime']:row for row in rows}
            if not checkpoint:
                candidates=rows
                scan_next=None
            else:
                urgent=[]
                unchanged=[]
                for row in rows:
                    old=previous.get(row['openTime'])
                    if old==row:
                        unchanged.append(row)
                    else:
                        if old is not None:urgent.append(old)
                        urgent.append(row)
                urgent.extend(row for row in previous_rows
                              if row['openTime'] not in incoming)
                start=_EVIDENCE_SCAN.get(key,0) % max(1,len(unchanged))
                maintenance=(unchanged[start:start+32] or unchanged[:32])
                scan_next=(start+len(maintenance)) % max(1,len(unchanged))
                candidates=[]
                seen=set()
                for row in urgent+maintenance:
                    identity=(row['openTime'],json.dumps(
                        row,sort_keys=True,separators=(',',':'),allow_nan=False))
                    if identity not in seen:
                        seen.add(identity);candidates.append(row)
            lookup_phase='clocks'
            # A range scan followed by GROUP BY still visited every stored
            # revision in the interval and exceeded the production statement
            # bound. Probe each validated incoming clock by the PK prefix and
            # stop after the first matching revision instead.
            recorded=set()
            # Keep each exact-clock probe below the same bounded statement
            # shape as the revision and insert lookups. A single 1200+ clock
            # array still required enough cold PK probes to exceed the
            # production statement budget even though it no longer scanned a
            # range. Chunking changes neither the clocks checked nor the
            # fail-closed transaction boundary.
            clocks_to_probe=list(dict.fromkeys(row['openTime'] for row in candidates))
            for start in range(0,len(clocks_to_probe),32):
                clocks=clocks_to_probe[start:start+32]
                recorded.update(row[0] for row in conn.execute('''SELECT candidate.open_time
                    FROM unnest(%s::bigint[]) AS candidate(open_time)
                    JOIN LATERAL (
                        SELECT 1 FROM bob_candle_evidence evidence
                        WHERE evidence.source_key=%s
                            AND evidence.open_time=candidate.open_time
                        LIMIT 1
                    ) found ON TRUE''',(clocks,key)).fetchall())
            known={}
            lookup_phase='revisions'
            recorded_clocks=[clock for clock in clocks_to_probe if clock in recorded]
            for start in range(0,len(recorded_clocks),32):
                clocks=recorded_clocks[start:start+32]
                existing=conn.execute('''SELECT open_time,payload
                    FROM bob_candle_evidence
                    WHERE source_key=%s AND open_time=ANY(%s)''',(key,clocks)).fetchall()
                for open_time,stored in existing:
                    known.setdefault(open_time,[]).append(stored)
            evidence_rows=[row for row in candidates
                if row['openTime'] not in recorded or not any(
                    stored==row for stored in known.get(row['openTime'],[]))]
        except Exception as exc:
            print('BOB_CANDLE_WRITE stage=evidence batch=lookup phase=' +
                  lookup_phase + ' error=' + type(exc).__name__, flush=True)
            _safe_failure('evidence', key, len(rows), lookup_started, exc)
            raise
        evidence_batch_size = 32
        for start in range(0, len(evidence_rows), evidence_batch_size):
            # An advancing checkpoint mostly repeats already archived candles.
            # Filter by the complete revision key before INSERT so those rows
            # do not re-enter the write/conflict path on every source update.
            # ON CONFLICT remains necessary for concurrent first-time writers.
            batch_started = time.perf_counter()
            try:
                incoming_sql = """WITH incoming AS MATERIALIZED (
                    SELECT %s::text AS source_key,
                        (value->>'openTime')::numeric::bigint AS open_time,
                        encode(sha256(convert_to(value::text,'UTF8')),'hex') AS fingerprint,
                        value AS payload
                    FROM jsonb_array_elements(%s::jsonb)
                )"""
                insert_sql = """INSERT INTO bob_candle_evidence(source_key,open_time,fingerprint,payload)
                SELECT i.source_key,i.open_time,i.fingerprint,i.payload FROM incoming i
                WHERE NOT EXISTS (
                    SELECT 1 FROM bob_candle_evidence e
                    WHERE e.source_key=i.source_key AND e.open_time=i.open_time
                        AND e.fingerprint=i.fingerprint)
                ON CONFLICT DO NOTHING"""
                if key == 'xaus/1h' and os.environ.get('BOB_SOURCE_D1_TOKEN'):
                    statement = incoming_sql + ', added AS (' + insert_sql + """
                        RETURNING open_time,fingerprint)
                        INSERT INTO bob_xaus_h1_pending_originals(open_time,fingerprint)
                        SELECT open_time,fingerprint FROM added ON CONFLICT DO NOTHING"""
                else:
                    statement = incoming_sql + ' ' + insert_sql
                conn.execute(statement,(key,json.dumps(
                    evidence_rows[start:start+evidence_batch_size],allow_nan=False)))
            except Exception as exc:
                # Keep the established marker for existing watchers; add a
                # correlated bounded context line without emitting SQL or data.
                print('BOB_CANDLE_WRITE stage=evidence batch=' +
                      str(start//evidence_batch_size) +
                      ' error=' + type(exc).__name__, flush=True)
                _safe_failure('evidence', key, len(evidence_rows[start:start+evidence_batch_size]),
                              batch_started, exc, batch=start//evidence_batch_size)
                raise
        checkpoint_started = time.perf_counter()
        try:
            conn.execute('''INSERT INTO bob_candle_checkpoints(key,latest,payload) VALUES(%s,%s,%s::jsonb)
                ON CONFLICT(key) DO UPDATE SET latest=excluded.latest,payload=excluded.payload,saved_at=now()
                WHERE (excluded.latest>bob_candle_checkpoints.latest OR
                    (excluded.latest=bob_candle_checkpoints.latest AND jsonb_array_length(excluded.payload)>=jsonb_array_length(bob_candle_checkpoints.payload)))
                    AND bob_candle_checkpoints.payload IS DISTINCT FROM excluded.payload''',
                (key,rows[-1]['openTime'],json.dumps(rows,allow_nan=False)))
            if scan_next is not None:_EVIDENCE_SCAN[key]=scan_next
        except Exception as exc:
            _safe_failure('checkpoint', key, len(rows), checkpoint_started, exc)
            raise
    return {'ok':True}


def request(action,payload):
    if payload.get('key') == 'statistics' and os.environ.get('SCANNER_STATISTICS_TOKEN'):
        import cloudflare_source_state
        return cloudflare_source_state.handle(action, payload, None, token=os.environ['SCANNER_STATISTICS_TOKEN'])
    base=os.environ.get('PUSH_SERVICE_URL','').rstrip('/')
    token=os.environ.get('PUSH_SERVICE_TOKEN','')
    if not base or not token:raise OSError('Checkpoint storage unavailable')
    if not base.startswith(('http://','https://')):base='http://'+base
    req=Request(base+'/market-candles/'+action,data=json.dumps(payload).encode(),
        headers={'Content-Type':'application/json','X-Bob-Push-Token':token},method='POST')
    with build_opener(NoRedirect()).open(req,timeout=5) as response:raw=response.read(1048577)
    if len(raw)>1048576:raise ValueError('Checkpoint response too large')
    result=json.loads(raw)
    if not isinstance(result,dict):raise ValueError('Invalid checkpoint response')
    return result


def _restored_window(archived, current, limit):
    """Restore only older original clocks when live observations won the startup race."""
    if not current or archived[-1]['openTime'] > current[-1]['openTime']:
        return archived[-limit:]
    if len(current) >= limit or archived[0]['openTime'] >= current[0]['openTime']:
        return current[-limit:]
    prefix = [bar for bar in archived if bar['openTime'] < current[0]['openTime']]
    return (prefix + current)[-limit:]


def restore(server):
    restored=0
    # Restore counts first, then source-separated series. No source timestamps change.
    statistics=request('read',{'key':'statistics'}).get('statistics',{})
    with _LOCK:
        if isinstance(statistics,dict):_STATS.update(statistics)
    for key in sorted(KEYS):
        if os.environ.get('BOB_DIRECT_CANDLE_RESTORE') == '1':
            from cloudflare_candle_publish import exchange, verified_rows
            token = os.environ.get('CANDLE_OBSERVATION_TOKEN')
            if not token:
                raise ValueError('Direct candle restore requires an observation token')
            rows = verified_rows(key, exchange(key, token, 'GET'))
            if os.environ.get('BOB_CANDLE_WRITER') in ('verify', 'external'):
                _CONFIRMED_ROWS[key] = {bar['openTime']: bar for bar in rows}
        else:
            rows = validated(key, request('read', {'key':key}).get('rows', []))
        if not rows:continue
        source,tf=key.split('/')
        with _LOCK:
            current=_ROWS.get(key,[])
            rows = _restored_window(rows, current, 2000)
            _ROWS[key] = rows
        # Active-memory selection still enforces original clocks and source isolation.
        server.retain_technical_history(tf,rows)
        if source=='biquote':
            import technical_candles
            with technical_candles._locks[tf]:
                saved=technical_candles._cache.get(tf)
                current=saved[1] if saved else []
                merged = _restored_window(rows, current, 1000)
                # Keep the existing poll deadline when restoring an older prefix.
                last_poll = saved[0] if saved else 0
                technical_candles._cache[tf] = (last_poll, [dict(row) for row in merged])
        if source=='xaus':
            with server._ema_backfill_lock:
                current=server._ema_backfill_series.get(tf,[])
                merged = _restored_window(rows, current, 2000)
                server._ema_backfill_series[tf] = [dict(row) for row in merged]
        restored+=1
    with _LOCK:_STORAGE.update(restoredSeries=restored,state='ready')


def cycle(server, now=None, paused=False):
    now=time.time() if now is None else now
    with _LOCK:
        # observe() and restore() publish new lists under _LOCK. Consumer
        # caches receive detached dicts; no full 12x2000 candle deep copy
        # is needed every 30 seconds. In-flight snapshots retain all original
        # revisions even if a newer source update replaces a list.
        snapshots=dict(_ROWS)
        for key in sorted(KEYS):
            rows=snapshots.get(key,[])
            check=_CHECKS.get(key,{})
            state=classify(rows,key.split('/')[1],now)
            if check.get('error') in ('unavailable','incomplete'):state=check['error']
            if paused:state='paused'
            if not rows and not check and now-_STARTED<90:state='unknown'
            _STATS[key]=transition(_STATS.get(key),state,now,rows[-1]['openTime'] if rows else None)
    live=getattr(server,'_live_cache',None) or {}
    active_frames=(live.get('history') or {}).get('bars_by_tf') or {}
    for tf in FRAMES:
        rows=active_frames.get(tf,[])
        state='paused' if paused else classify(rows,tf,now)
        if not rows and now-_STARTED<90:state='unknown'
        with _LOCK:
            key='analysis/'+tf
            _STATS[key]=transition(_STATS.get(key),state,now)
    from datetime import datetime
    spots=(getattr(server,'_live_cache',None) or {}).get('spots',{})
    try:
        at=datetime.fromisoformat(spots['spot_price_as_of'].replace('Z','+00:00')).timestamp()
        state='current' if 0<=now-at<=120 else 'stale'
        if not spots.get('is_genuine_xauusd_spot'):state='incomplete'
    except (KeyError,ValueError,TypeError,AttributeError):
        at=None
        state='unknown' if now-_STARTED<90 else 'unavailable'
    with _LOCK:_STATS['spot/Gold-API']=transition(_STATS.get('spot/Gold-API'),'paused' if paused else state,now,at*1000 if at else None)
    failed = None
    for key,rows in snapshots.items():
        digest = hashlib.sha256()
        for token in json.JSONEncoder(separators=(',', ':')).iterencode(rows):
            digest.update(token.encode('utf-8'))
        digest = digest.digest()
        if _SAVED.get(key)==digest:continue
        request_started = time.perf_counter()
        try:
            mode = os.environ.get('BOB_CANDLE_WRITER', 'render')
            if mode != 'external':
                result = request('write', {'key':key, 'rows':rows})
                if result.get('ok') is not True:
                    raise ValueError('Checkpoint write not acknowledged')
            if mode in ('verify', 'external'):
                from external_candle_observation import confirm_revisions
                previous = _CONFIRMED_ROWS.get(key, {})
                changed = [bar for bar in rows if bar != previous.get(bar['openTime'])]
                confirm_revisions(key, changed)
                _CONFIRMED_ROWS[key] = {bar['openTime']: bar for bar in rows}
                print(f'BOB_CANDLE_RECEIPT mode={mode} key={key} changes={len(changed)}', flush=True)
        except (OSError, ValueError, TypeError) as exc:
            # The key is an allowlisted original candle series and never a URL.
            # One error may not starve later series or reliability heartbeat.
            _safe_failure('series', key, len(rows), request_started, exc)
            if failed is None:
                failed = exc
            continue
        _SAVED[key]=digest
    global _BATCH_SUPPORTED, _PENDING_STATS, _LAST_STATS_ACK
    with _LOCK:
        stats = {key: {field: row.get(field) for field in ('state', 'checkedAt', 'sourceAt')}
                 for key, row in _STATS.items()}
    states = {key: row['state'] for key, row in stats.items()}
    # Only the single checkpoint worker owns this buffer. Flush changes at once.
    # Keep both original observations so outage durations survive batching.
    if (_BATCH_SUPPORTED and _PENDING_STATS is None and _LAST_STATS_ACK
            and 0 < now - _LAST_STATS_ACK[0] < 45 and states == _LAST_STATS_ACK[1]
            and failed is None):
        _PENDING_STATS = (now, stats)
        return
    packet = {'key':'statistics', 'statistics':stats, 'ownerStartedAt':_STARTED}
    if _PENDING_STATS and 0 <= now - _PENDING_STATS[0] < 150:
        packet['previousObservation'] = _PENDING_STATS[1]
    request_started = time.perf_counter()
    try:
        result = request('write', packet)
        if result.get('ok') is not True:
            raise ValueError('Statistics write not acknowledged')
    except (OSError, ValueError, TypeError) as exc:
        _safe_failure('statistics', 'statistics', len(stats), request_started, exc)
        raise
    layout = result.get('sourceLayout')
    accepted = result.get('acceptedObservations')
    if layout in ('per-source', 'legacy', 'cloudflare-d1') and type(accepted) is int:
        print(f'BOB_SOURCE_ROWS committed layout={layout} observations={accepted}', flush=True)
    _BATCH_SUPPORTED = result.get('acceptsObservationPair') is True
    _PENDING_STATS = None
    _LAST_STATS_ACK = (now, states)
    with _LOCK:
        if isinstance(result.get('statistics'),dict):_STATS.update(result['statistics'])
    if failed is not None:
        raise failed
    with _LOCK:_STORAGE.update(state='ready',lastSavedAt=now)


# Process-local provider market state: only for the forward H1 count display.
_HOUR_COUNT_STATE = None
_HOUR_COUNT_ATTEMPT = None


def refresh_hour_count(server, *, now=None):
    """Existing checkpoint worker; bounded to one provider-state probe per 5 min."""
    from datetime import datetime, timezone
    import market_session_calendar as calendar
    global _HOUR_COUNT_STATE, _HOUR_COUNT_ATTEMPT
    now = time.time() if now is None else now
    clock = datetime.fromtimestamp(now, timezone.utc)
    with _LOCK:
        previous = _HOUR_COUNT_STATE or {}
        rows = _ROWS.get('biquote/1h', [])
        # Holidays, an observed closure awaiting reopening, or absent/stale
        # H1: normal healthy sessions require no additional provider probe.
        stale = not rows or now*1000-rows[-1]['openTime']>7200000
        if not (calendar.advisory(clock) or previous.get('providerState')=='closed' or stale):
            return
        if _HOUR_COUNT_ATTEMPT is not None and now-_HOUR_COUNT_ATTEMPT<300:
            return
        _HOUR_COUNT_ATTEMPT = now
    try:
        payload = server.fetch_json('https://biquote.io/api/XAUUSD', retries=0, timeout=5)
        result = calendar.biquote_counting_status(payload, clock)
    except (OSError, ValueError, TypeError, RuntimeError, KeyError):
        result = calendar.biquote_counting_status(None, clock)
    with _LOCK:
        _HOUR_COUNT_STATE = result


def hourly_count_snapshot(now=None):
    """Keep actual original H1 observations separate from expected hours."""
    now = time.time() if now is None else now
    with _LOCK:
        result = dict(_HOUR_COUNT_STATE or {
            'status':'not-observed','countingPaused':None,'expectedNewHours':None,
            'researchOnly':True,'tradeApproved':False,'historicalGapVerified':False})
        age = now*1000-result.get('observedAt',0)
        if result.get('observedAt') is not None and not 0<=age<=330000:
            result.update(status='unknown',countingPaused=None,expectedNewHours=None)
        rows = _ROWS.get('biquote/1h', [])
        result['archivedClosedHours'] = len(rows)
        result['lastOriginalHourOpenAt'] = rows[-1]['openTime'] if rows else None
        return result


def snapshot():
    with _LOCK:
        if _STORAGE.get('state') != 'weekend-paused' and _STORAGE.get('lastSavedAt') and time.time()-_STORAGE['lastSavedAt']>120:
            _STORAGE['state']='stale'
        resources=copy.deepcopy(_STATS)
        for row in resources.values():
            row['availabilityWindows']=source_availability.windows(row,time.time())
            row.pop('availabilityHours',None)
        return {'status':'observed','storage':dict(_STORAGE),'sources':resources,
        'dmiArchiveRecovery':copy.deepcopy(_DMI_ARCHIVE_STATUS),
        'hourlyCounting':hourly_count_snapshot(),
        'note':'Beobachtete Ausfallzeiten seit Messbeginn; Überwachungslücken werden separat gezählt. Keine Handelsfreigabe.'}


# Bounded process-local archive readback; never persisted or used by native candles.
_DMI_ARCHIVE_READBACK = None
_DMI_ARCHIVE_ATTEMPT = None
_DMI_ARCHIVE_STATUS = {'status':'not-observed','researchOnly':True,'tradeApproved':False}


def refresh_dmi_archive(server, *, now=None):
    """Called by the existing checkpoint worker in preparation or trading."""
    global _DMI_ARCHIVE_READBACK, _DMI_ARCHIVE_ATTEMPT, _DMI_ARCHIVE_STATUS
    from offline_bob_hour_archive import gap_plan
    now = time.time() if now is None else now
    live = getattr(server, '_live_cache', None) or {}
    native = (live.get('history') or {}).get('bars_by_tf', {}).get('1h', [])
    plan = gap_plan(native, now_ms=int(now*1000))
    if plan is None:
        return
    key, clocks, _ = plan
    with _LOCK:
        if _DMI_ARCHIVE_ATTEMPT is not None and now-_DMI_ARCHIVE_ATTEMPT < 300:
            return
        _DMI_ARCHIVE_ATTEMPT = now
        _DMI_ARCHIVE_READBACK = None
        _DMI_ARCHIVE_STATUS = dict(status='checking', researchOnly=True, tradeApproved=False,
                                   sourceKey=key, attemptedAt=int(now*1000),
                                   requestedClocks=list(clocks), requested=len(clocks))
    request_context = ' source=' + key + ' requestedOpenMs=' + ','.join(map(str, clocks))
    try:
        result = request('read', {'key':key, 'purpose':'hourly-gap-research',
                                  'missingClocks':clocks})
        if (not isinstance(result,dict) or result.get('sourceKey') != key
                or result.get('version') != 'bounded-original-hour-lookup-v1'
                or result.get('researchOnly') is not True or result.get('tradeApproved') is not False
                or not all(isinstance(result.get(k),list) for k in
                           ('recovered','missingClocks','ambiguousClocks','invalidClocks'))):
            raise ValueError('invalid archive readback')
        recovered = [entry.get('originalOpenAt') for entry in result['recovered']
                     if isinstance(entry,dict)]
        categories = [recovered, result['missingClocks'], result['ambiguousClocks'],
                      result['invalidClocks']]
        all_clocks = [t for group in categories for t in group]
        if (len(recovered) != len(result['recovered'])
                or any(type(t) is not int for t in all_clocks)
                or sorted(all_clocks) != sorted(clocks)
                or result.get('complete') is not (len(recovered) == len(clocks))):
            raise ValueError('inconsistent archive clocks')
        with _LOCK:
            _DMI_ARCHIVE_READBACK = result
            _DMI_ARCHIVE_STATUS.update(status='complete' if result['complete'] else 'partial',
                                       recovered=len(recovered), missing=len(categories[1]),
                                       ambiguous=len(categories[2]), invalid=len(categories[3]),
                                       recoveredClocks=recovered,
                                       completedAt=int(time.time()*1000))
        print('BOB_DMI_ARCHIVE_READ recovered=' + str(len(recovered))
              + ' missing=' + str(len(categories[1])) + ' ambiguous=' + str(len(categories[2]))
              + ' invalid=' + str(len(categories[3])) + request_context, flush=True)
    except (OSError, ValueError, TypeError, RuntimeError) as exc:
        with _LOCK:
            _DMI_ARCHIVE_STATUS.update(status='unavailable', error=type(exc).__name__,
                                       completedAt=int(time.time()*1000))
        print('BOB_DMI_ARCHIVE_READ unavailable' + request_context, flush=True)


def dmi_archive_candidate(native, *, now=None):
    """No I/O in bundle creation; validate against the current native series."""
    from offline_bob_hour_archive import candidate_from_readback
    now = time.time() if now is None else now
    with _LOCK:
        result = _DMI_ARCHIVE_READBACK
        attempt = _DMI_ARCHIVE_ATTEMPT
    if attempt is None or not 0 <= now-attempt <= 300:
        return []
    return candidate_from_readback(native, result, now_ms=int(now*1000))


_DMI_PREFLIGHT_STATE = None


def refresh_dmi_preflight(server, *, now=None):
    """Warm the existing bounded H1 alternatives during 07:30 preparation."""
    global _DMI_PREFLIGHT_STATE
    now = time.time() if now is None else now
    live = getattr(server, '_live_cache', None) or {}
    native = (live.get('history') or {}).get('bars_by_tf', {}).get('1h', [])
    if not native:
        state = 'missing-native'
    elif server._dmi_hourly_ready(native, now):
        state = 'native-ready'
    elif server._dmi_hourly_ready(server.dmi_hourly_alternative(native, now), now):
        state = 'alternate-ready'
    else:
        # This is the same five-minute, eight-second XAUS admission already
        # used by the H1 analysis worker. It never replaces native candles.
        server._refresh_dmi_hourly_if_needed(native)
        state = ('alternate-ready'
                 if server._dmi_hourly_ready(
                     server.dmi_hourly_alternative(native, now), now)
                 else 'warming')
    if state != _DMI_PREFLIGHT_STATE:
        print('BOB_CANDLE_PREFLIGHT h1=' + state, flush=True)
        _DMI_PREFLIGHT_STATE = state
    return {'state':state, 'researchOnly':True, 'tradeApproved':False}


def refresh_scheduled_recovery(server, session, *, now=None):
    """Use the existing checkpoint scheduler; never create another worker."""
    if session == 'preparation':
        refresh_dmi_preflight(server, now=now)
        # The exact original-hour readback is already capped at twelve clocks
        # and one attempt per five minutes. Preparation fixes only its timing.
        refresh_dmi_archive(server, now=now)
    elif session == 'trading':
        refresh_hour_count(server, now=now)
        refresh_dmi_archive(server, now=now)


def _loop():
    import server, background_push
    restored=False
    while True:
        try:
            weekend_left = background_push.gold_weekend_seconds_remaining()
            if weekend_left > 0:
                with _LOCK:
                    _STORAGE['state'] = 'weekend-paused'
                time.sleep(weekend_left)
                continue
            if not restored:
                restore(server)
                restored=True
            session=background_push.degiro_session()
            cycle(server,paused=session!='trading')
            refresh_scheduled_recovery(server,session)
        except Exception as exc:
            with _LOCK:_STORAGE['state']='unavailable'
            print('BOB_CANDLE_ARCHIVE state=unavailable error='+type(exc).__name__,flush=True)
        time.sleep(30)


def start():
    global _THREAD
    with _LOCK:
        if _THREAD is None or not _THREAD.is_alive():
            _THREAD=threading.Thread(target=_loop,name='bob-candle-checkpoints',daemon=True)
            _THREAD.start()
