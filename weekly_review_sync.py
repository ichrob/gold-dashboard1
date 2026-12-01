"""Replicate just the seven-day report inputs. The source transaction owns its change marker."""
import json
import math
import os
import threading
import time
from datetime import datetime, timedelta, time as local_time
from urllib.request import Request, build_opener

from bob_auth import NoRedirect
from improvement_operations import ZONE

CAMPAIGN = 'better-v1-20261019'
URL = 'https://bob-weekly-review.robsimon.workers.dev'
NOTE = ('Signal-Fälle nach angenommenen Standardkosten, keine echten Trade-Gewinne. '
        'Verschiedene Regelstände werden hier nur gezählt, nicht als gemeinsamer Vorteil bewertet.')
TOKEN = 'BOB_WEEKLY_D1_TOKEN'
SCHEMA_APPROVAL = 'BOB_WEEKLY_D1_SCHEMA_APPROVED'
LOCK = 736981039


def call(path, data=None):
    body = None if data is None else json.dumps(data, allow_nan=False, separators=(',', ':')).encode()
    req = Request(URL + path, data=body, headers={
        'Authorization':'Bearer '+os.environ[TOKEN], 'Content-Type':'application/json',
        'User-Agent':'Bob-Weekly-Review/1.0'})
    with build_opener(NoRedirect()).open(req, timeout=5) as response:
        raw = response.read(131073)
    if len(raw)>131072:
        raise ValueError('Weekly result exceeds limit')
    return json.loads(raw)


def calendar(now, start):
    today = datetime.fromtimestamp(now/1000,ZONE).date()
    first = max(datetime.fromtimestamp(start/1000,ZONE).date(),today-timedelta(days=6))
    days = []
    def clock(day,hour):
        return int(datetime.combine(day,local_time(hour),tzinfo=ZONE).timestamp()*1000)
    day = first
    while day<=today:
        if day.weekday()<5:
            days.append(dict(day=day.isoformat(),open=clock(day,8),close=clock(day,22)))
        day += timedelta(days=1)
    return dict(at=now,firstSlot=clock(first,0),days=days)


def bootstrap(conn, floor):
    if conn.execute("SELECT to_regclass('bob_weekly_sync_state_v1')").fetchone()[0]:
        return
    conn.execute("SET LOCAL lock_timeout='2000ms'")
    conn.execute("CREATE SEQUENCE bob_weekly_change_seq_v1")
    conn.execute("""CREATE TABLE bob_weekly_dirty_v1(kind text,slot bigint,rev bigint NOT NULL
        DEFAULT nextval('bob_weekly_change_seq_v1'),PRIMARY KEY(kind,slot))""")
    conn.execute("""CREATE TABLE bob_weekly_sync_state_v1(id integer PRIMARY KEY, verified boolean NOT NULL,
        published bigint NOT NULL, result jsonb, dirty boolean NOT NULL DEFAULT true)""")
    conn.execute("INSERT INTO bob_weekly_sync_state_v1 VALUES(1,false,0,NULL,true)")
    conn.execute("""CREATE FUNCTION bob_weekly_changed_v1() RETURNS trigger LANGUAGE plpgsql AS $$
    BEGIN
      IF TG_OP='UPDATE' THEN
        IF (OLD.campaign,OLD.slot,OLD.day) IS NOT DISTINCT FROM (NEW.campaign,NEW.slot,NEW.day) THEN
          IF TG_ARGV[0]='o' THEN
            IF (OLD.valid,OLD.payload->'priceAt') IS NOT DISTINCT FROM
               (NEW.valid,NEW.payload->'priceAt') THEN RETURN NULL; END IF;
          ELSE
            IF (OLD.payload->'valid',OLD.payload->'ready',OLD.payload->'adx',OLD.payload->'at',OLD.outcome)
               IS NOT DISTINCT FROM
               (NEW.payload->'valid',NEW.payload->'ready',NEW.payload->'adx',NEW.payload->'at',NEW.outcome)
               THEN RETURN NULL; END IF;
          END IF;
        END IF;
      END IF;
      IF TG_OP IN ('DELETE','UPDATE') THEN
        IF OLD.campaign='better-v1-20261019' THEN
          INSERT INTO bob_weekly_dirty_v1(kind,slot) VALUES(TG_ARGV[0],OLD.slot)
          ON CONFLICT(kind,slot) DO UPDATE SET rev=excluded.rev;
        END IF;
      END IF;
      IF TG_OP IN ('INSERT','UPDATE') THEN
        IF NEW.campaign='better-v1-20261019' AND
           (TG_OP='INSERT' OR (OLD.campaign,OLD.slot) IS DISTINCT FROM (NEW.campaign,NEW.slot)) THEN
          INSERT INTO bob_weekly_dirty_v1(kind,slot) VALUES(TG_ARGV[0],NEW.slot)
          ON CONFLICT(kind,slot) DO UPDATE SET rev=excluded.rev;
        END IF;
      END IF;
      RETURN NULL;
    END $$""")
    for kind, table in [('o','bob_improvement_observations'),('t','bob_improvement_trials')]:
        conn.execute(f"""CREATE TRIGGER bob_weekly_changed AFTER INSERT OR UPDATE OR DELETE ON {table}
            FOR EACH ROW EXECUTE FUNCTION bob_weekly_changed_v1('{kind}')""")
        conn.execute(f"""CREATE FUNCTION bob_weekly_truncate_{kind}_v1() RETURNS trigger LANGUAGE plpgsql AS $$
            BEGIN INSERT INTO bob_weekly_dirty_v1(kind,slot) SELECT '{kind}',slot FROM {table}
            WHERE campaign='better-v1-20261019' ON CONFLICT(kind,slot) DO UPDATE SET rev=excluded.rev;
            RETURN NULL; END $$""")
        conn.execute(f"""CREATE TRIGGER bob_weekly_truncate BEFORE TRUNCATE ON {table}
            FOR EACH STATEMENT EXECUTE FUNCTION bob_weekly_truncate_{kind}_v1()""")
        conn.execute(f"""INSERT INTO bob_weekly_dirty_v1(kind,slot) SELECT %s,slot FROM {table}
            WHERE campaign=%s AND slot>=%s ON CONFLICT DO NOTHING""",(kind,CAMPAIGN,floor))


def batch(conn):
    rows = conn.execute("""WITH k AS MATERIALIZED (SELECT * FROM bob_weekly_dirty_v1
        ORDER BY kind,slot LIMIT 256)
        SELECT k.kind,k.slot,k.rev,coalesce(o.day,t.day),o.valid,
          CASE WHEN o.valid THEN (o.payload->>'priceAt')::double precision END,
          t.payload->'valid',t.payload->'ready',t.payload->'adx',t.payload->'at',
          t.outcome IS NOT NULL AND t.outcome<>'{}'::jsonb,
          t.outcome->'scenarios'->0->'baseline'
        FROM k LEFT JOIN bob_improvement_observations o ON k.kind='o' AND o.campaign=%s AND o.slot=k.slot
        LEFT JOIN bob_improvement_trials t ON k.kind='t' AND t.campaign=%s AND t.slot=k.slot
        ORDER BY k.kind,k.slot""",(CAMPAIGN,CAMPAIGN)).fetchall()
    result=[]
    for kind,slot,rev,day,valid,price,trial_valid,ready,adx,at,completed,baseline in rows:
        eligible=bool(trial_valid and ready and type(adx) in (int,float) and math.isfinite(adx))
        sign=(baseline>0)-(baseline<0) if completed else 0
        result.append([kind,slot,rev,day,int(bool(valid)),price,int(eligible),at,int(completed),sign])
    return result


def sync(db):
    from closed_market_policy import closed_seconds
    remaining = closed_seconds('gold')
    if remaining > 0:
        return remaining
    import improvement_operations as ops
    import improvement_tracker as tracker
    now=int(time.time()*1000)
    window=calendar(now,tracker.START)
    with db() as conn:
        conn.execute('SET TRANSACTION ISOLATION LEVEL REPEATABLE READ')
        if not conn.execute('SELECT pg_try_advisory_xact_lock(%s)',(LOCK,)).fetchone()[0]:
            return 5
        if not conn.execute("SELECT to_regclass('bob_weekly_sync_state_v1')").fetchone()[0]:
            bootstrap(conn,window['firstSlot'])
            return 0.5
        changes=batch(conn)
        if changes:
            if call('/sync',changes)!={'ok':True}:
                raise ValueError('Unconfirmed weekly batch')
            conn.execute("""DELETE FROM bob_weekly_dirty_v1 d USING jsonb_array_elements(%s::jsonb) a
                WHERE d.kind=a->>0 AND d.slot=(a->>1)::bigint AND d.rev=(a->>2)::bigint""",
                (json.dumps([r[:3] for r in changes]),))
            conn.execute("UPDATE bob_weekly_sync_state_v1 SET dirty=true WHERE id=1 AND NOT dirty")
            return 0.5
        verified,last,previous,dirty=conn.execute('SELECT verified,published,result,dirty FROM bob_weekly_sync_state_v1 WHERE id=1').fetchone()
        # Recompute on the normal clock only while expectations can change, plus
        # once on a date change. Dirtied inputs invalidate published below.
        local=datetime.fromtimestamp(now/1000,ZONE)
        same_date=datetime.fromtimestamp(last/1000,ZONE).date()==local.date()
        if verified and previous:
            if now-last<900000:
                return 30
            if same_date and not dirty and (local.weekday()>=5 or
                    local.hour>=23 and datetime.fromtimestamp(last/1000,ZONE).hour>=23):
                return 30
        report=call('/calculate',window)
        if report.get('at')!=now or [r['day'] for r in report['rows']]!=[d['day'] for d in window['days']]:
            raise ValueError('Invalid weekly report')
        if not verified:
            trials=conn.execute("""SELECT day,phase,payload,outcome FROM bob_improvement_trials
                WHERE campaign=%s AND day>=%s ORDER BY slot""",(CAMPAIGN,window['days'][0]['day'])).fetchall()
            reference=ops.daily(conn,CAMPAIGN,now,tracker.START,trials)
            if sum(r['observed']>0 for r in reference)<2:
                raise ValueError('Insufficient multi-day comparison')
            if [dict(r,note=NOTE) for r in report['rows']]!=reference:
                raise ValueError('Weekly parity mismatch')
        if call('/publish',report)!={'ok':True}:
            raise ValueError('Unconfirmed weekly report')
        conn.execute("""UPDATE bob_weekly_sync_state_v1 SET verified=true,dirty=false,published=%s,result=%s::jsonb WHERE id=1""",
                     (now,json.dumps(report)))
        if not verified:
            print('BOB_WEEKLY_D1 parity=passed days='+str(len(report['rows']))+' observed='+str(sum(r['observed'] for r in report['rows'])),flush=True)
    return 30


def start(db):
    if not os.environ.get(TOKEN):
        return
    if os.environ.get(SCHEMA_APPROVAL) != '1':
        print('BOB_WEEKLY_D1 state=waiting-schema-approval', flush=True)
        return
    def loop():
        while True:
            try:
                delay=sync(db)
            except Exception as exc:
                print('BOB_WEEKLY_D1 error='+type(exc).__name__+' status='+str(getattr(exc,'code',None)),flush=True)
                delay=30
            time.sleep(delay)
    threading.Thread(target=loop,name='bob-weekly-d1',daemon=True).start()


def read(conn):
    if not os.environ.get(TOKEN):
        return None
    if not conn.execute("SELECT to_regclass('bob_weekly_sync_state_v1')").fetchone()[0]:
        return None
    verified, saved=conn.execute("SELECT verified,result FROM bob_weekly_sync_state_v1 WHERE id=1").fetchone()
    if not verified:
        return None
    try:
        latest=call('/latest')
        if not latest or latest['at']<saved['at'] or not isinstance(latest['rows'],list):
            raise ValueError('Missing weekly result')
        return latest,'cloudflare-d1'
    except (OSError,ValueError,TypeError,KeyError):
        return saved,'last-confirmed'
