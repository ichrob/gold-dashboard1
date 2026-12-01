"""Frozen four-hour Gold-reference plan tests on observed source quotes only."""
import hashlib
import json
import math
import time
from datetime import datetime, timedelta, timezone

VERSION = 'stop-target-observed-v1'
WINDOW_SECONDS = 4 * 3600
MAX_GAP_SECONDS = 90

def valid_plan(plan):
    if not isinstance(plan, dict) or plan.get('unit') != 'USD/oz':
        return False
    if plan.get('kind') not in ('candidate', 'active-monitor'):
        return False
    values = [plan.get(k) for k in ('entry', 'stop', 'target')]
    if not all(isinstance(v, (int, float)) and not isinstance(v, bool)
               and math.isfinite(v) and v > 0 for v in values):
        return False
    entry, stop, target = values
    return (stop < entry < target if plan.get('direction') == 'LONG' else
            target < entry < stop if plan.get('direction') == 'SHORT' else False)

def init(conn):
    conn.execute('''CREATE TABLE IF NOT EXISTS bob_stop_target_tests (
        id TEXT PRIMARY KEY, decision_id TEXT NOT NULL REFERENCES bob_decision_audit(id) ON DELETE CASCADE,
        started_at TIMESTAMPTZ NOT NULL, ends_at TIMESTAMPTZ NOT NULL,
        plan JSONB NOT NULL, result JSONB NOT NULL,
        checked_at TIMESTAMPTZ, complete BOOLEAN NOT NULL DEFAULT FALSE)''')
    conn.execute('CREATE INDEX IF NOT EXISTS bob_stop_target_started ON bob_stop_target_tests(started_at)')
    conn.execute('''CREATE INDEX IF NOT EXISTS bob_stop_target_pending
        ON bob_stop_target_tests(checked_at NULLS FIRST) WHERE complete=FALSE''')

def register(conn, decision_id, record):
    plan = record.get('plan')
    # Already-existing historical decisions are not retroactively registered.
    # Active-monitor snapshots with a profit stop beyond entry require a separate
    # lifecycle evaluation; they must not be mislabeled as a new initial plan.
    if not valid_plan(plan) or not record.get('marketEvaluable'):
        return
    now = record['recordedAt']
    source_at = record.get('priceAt')
    try:
        if isinstance(source_at,str):
            source_at = datetime.fromisoformat(source_at.replace('Z','+00:00')).timestamp()*1000
        if isinstance(source_at,bool) or not isinstance(source_at,(int,float)) or not 0 <= now-source_at <= 60000:
            return
    except (ValueError,TypeError):
        return
    identity = dict(version=VERSION, rule=record.get('ruleVersion'), bar=record.get('barAt'),
                    plan={k: plan.get(k) for k in ('kind','direction','entry','stop','target','unit','isin')})
    key = hashlib.sha256(json.dumps(identity, sort_keys=True).encode()).hexdigest()
    start = datetime.fromtimestamp(now / 1000, timezone.utc)
    result = dict(version=VERSION, lifecycleEnabled=plan.get('kind')=='candidate', status='pending', note=NOTE, samples=0,
                  modelOnly=True, productReturnKnown=False)
    conn.execute('''INSERT INTO bob_stop_target_tests(id,decision_id,started_at,ends_at,plan,result)
        VALUES(%s,%s,%s,%s,%s::jsonb,%s::jsonb) ON CONFLICT(id) DO NOTHING''',
        (key, decision_id, start, start + timedelta(seconds=WINDOW_SECONDS),
         json.dumps(plan), json.dumps(result)))

NOTE = ('Fester ursprünglicher Gold-Referenzplan, maximal vier Stunden ab Speicherung. '
        'Nur beobachtete Spotkurse; Bewegungen zwischen Messungen sind unbekannt. '
        'Keine Order, keine Stop-Ausführung, keine Produktnettorendite. '
        'Nachgezogene Stops und verlängerte Ziele werden damit nicht als Trade-Lebenszyklus bewertet.')

def evaluate(plan, start, end, points, now, *, prior=None):
    result = dict(version=VERSION, status='pending', note=NOTE, samples=0,
                  modelOnly=True, productReturnKnown=False, maxGapSeconds=0,
                  firstObserved=None, observedAt=None, observedPrice=None)
    if not valid_plan(plan):
        return {**result, 'status': 'invalid-plan', 'complete': True}
    if prior:
        if prior["complete"]:
            return dict(prior)
        result = dict(prior)
    previous = start
    elapsed_end = min(now, end)
    # Prices at one identical source timestamp must agree; never choose a
    # favorable interpretation of conflicting records.
    seen = {}
    for at, price in sorted(points):
        if not start <= at <= elapsed_end:
            continue
        if (not isinstance(price, (int,float)) or isinstance(price,bool)
                or not math.isfinite(price) or price <= 0):
            continue
        if at in seen and seen[at] != price:
            return {**result, 'status': 'inconclusive', 'complete': True,
                    'reason': 'Widersprüchliche Kurse zur gleichen Quellenzeit'}
        seen[at] = price
    for at, price in sorted(seen.items()):
        result['samples'] += 1
        result['maxGapSeconds'] = max(result['maxGapSeconds'], (at-previous).total_seconds())
        previous = at
        long = plan['direction'] == 'LONG'
        hit = ('stop' if (price <= plan['stop'] if long else price >= plan['stop']) else
               'target' if (price >= plan['target'] if long else price <= plan['target']) else None)
        if hit:
            result.update(firstObserved=hit, observedAt=at.isoformat(), observedPrice=price,
                          status='inconclusive' if result['maxGapSeconds'] > MAX_GAP_SECONDS else 'observed-'+hit,
                          complete=True)
            if result['status'] == 'inconclusive':
                result['reason'] = 'Kurslücke vor dem ersten beobachteten Treffer; Reihenfolge nicht belegt'
            return result
    result['maxGapSeconds'] = max(result['maxGapSeconds'], max(0,(elapsed_end-previous).total_seconds()))
    complete = now >= end
    result['complete'] = complete
    if complete:
        result['status'] = 'inconclusive' if result['maxGapSeconds'] > MAX_GAP_SECONDS or not result['samples'] else 'no-observed-hit'
        if result['status'] == 'inconclusive':
            result['reason'] = 'Fehlende Kursabdeckung im Testzeitraum'
    return result

def advance_result(plan, start, end, points, now, lifecycle, prior=None, last_price=None):
    previous = prior or {}
    result = evaluate(plan, start, end, points, now, prior=previous.get("fixedPlan"))
    if lifecycle:
        variants = previous.get("variants", {})
        result["lifecycleEnabled"] = True
        result["lifecycle"] = {
            name: evaluate_lifecycle(plan, start, end, points, now, trailing=name=="trailing",
                                     prior=variants.get(name), last_price=last_price)
            for name in ("fixed", "trailing")}
        result["complete"] = all(item["complete"] for item in result["lifecycle"].values())
    return result


def checkpoint_result(plan, start, end, points, now, lifecycle, checkpoint=None):
    # Store gaps between observations separately from the still-growing gap to now.
    # A later quote can close that gap, even after a temporarily inconclusive report.
    checkpoint = checkpoint or {}
    cursor = datetime.fromisoformat(checkpoint["at"]) if checkpoint else start
    last_price = checkpoint.get("price")
    prior = checkpoint.get("state")
    valid = [(at, price) for at, price in points if isinstance(price, (int, float))
             and not isinstance(price, bool) and math.isfinite(price) and price > 0]
    if valid:
        at, price = valid[-1]
        fixed = evaluate(plan, cursor, end, valid, at, prior=(prior or {}).get("fixedPlan"))
        state = {"fixedPlan": fixed}
        if lifecycle:
            state["variants"] = {
                name: evaluate_lifecycle(plan, cursor, end, valid, at, trailing=name=="trailing",
                                         prior=(prior or {}).get("variants", {}).get(name),
                                         last_price=last_price)
                for name in ("fixed", "trailing")}
        prior, cursor, last_price = state, at, price
    result = advance_result(plan, cursor, end, [], now, lifecycle, prior, last_price)
    if points:
        checkpoint = {"at": cursor.isoformat(), "price": last_price, "state": prior,
                      "rows": checkpoint.get("rows", 0) + len(points),
                      "readAt": points[-1][0].isoformat()}
    if not checkpoint:
        checkpoint = {"at": start.isoformat(), "readAt": start.isoformat(),
                      "rows": 0, "price": None, "state": None}
    return result, checkpoint


_last_check = 0
_batch_after = ""
def harvest(conn):
    global _last_check, _batch_after
    if time.monotonic() - _last_check < 30:
        return
    # Rotate by key even when an unchanged result causes no physical row update.
    sql = """SELECT id,started_at,ends_at,plan,result,checked_at FROM bob_stop_target_tests
             WHERE complete=FALSE AND id>%s ORDER BY id LIMIT 20"""
    rows = conn.execute(sql, (_batch_after,)).fetchall()
    if not rows and _batch_after:
        rows = conn.execute(sql, ("",)).fetchall()
    now = datetime.now(timezone.utc)
    for key, start, end, plan, saved, checked in rows:
        checkpoint = saved.get("_progress")
        upper = min(end, now)
        if checkpoint:
            cursor = datetime.fromisoformat(checkpoint["readAt"])
            # The source primary key is immutable (writers insert ON CONFLICT DO NOTHING).
            # In one statement snapshot check the indexed prefix for late arrivals
            # and fetch only the price payloads beyond it.
            data = conn.execute("""SELECT NULL::timestamptz, NULL::float8, count(*)
                FROM bob_spot_observations WHERE stream='gold-api-xau-usd-v1'
                AND quote_at BETWEEN %s AND %s
                UNION ALL SELECT quote_at,price,NULL::bigint FROM bob_spot_observations
                WHERE stream='gold-api-xau-usd-v1' AND quote_at>%s AND quote_at<=%s
                ORDER BY 1 NULLS FIRST""", (start,cursor,cursor,upper)).fetchall()
            if data[0][2] == checkpoint["rows"] and cursor <= upper:
                points = [(at, price) for at, price, _ in data[1:]]
            else:
                checkpoint = None
        if not checkpoint:
            points = conn.execute("""SELECT quote_at,price FROM bob_spot_observations
                WHERE stream='gold-api-xau-usd-v1' AND quote_at BETWEEN %s AND %s
                ORDER BY quote_at""", (start,upper)).fetchall()
        result, progress = checkpoint_result(plan,start,end,points,now,
                                             saved.get("lifecycleEnabled",False),checkpoint)
        if progress and not result["complete"]:
            result["_progress"] = progress
        if (not points and checkpoint and not result["complete"]
                and result["status"] == saved.get("status")
                and all(item["status"] == saved.get("lifecycle", {}).get(name, {}).get("status")
                        for name, item in result.get("lifecycle", {}).items())):
            continue
        if result != saved:
            conn.execute("""UPDATE bob_stop_target_tests SET result=%s::jsonb,checked_at=%s,
                         complete=%s WHERE id=(SELECT id FROM bob_stop_target_tests WHERE id=%s
                         AND NOT complete AND checked_at IS NOT DISTINCT FROM %s FOR UPDATE SKIP LOCKED)
                         AND checked_at IS NOT DISTINCT FROM %s""",
                         (json.dumps(result),now,result["complete"],key,checked,checked))
    _batch_after = rows[-1][0] if rows else ""
    _last_check = time.monotonic()

def report(conn, start, end):
    counts = conn.execute('''SELECT result->>'status',count(*) FROM bob_stop_target_tests
        WHERE started_at >= %s AND started_at < %s GROUP BY 1''',(start,end)).fetchall()
    rows = conn.execute('''SELECT id,decision_id,started_at,ends_at,plan,result,checked_at
        FROM bob_stop_target_tests WHERE started_at >= %s AND started_at < %s
        ORDER BY started_at,id LIMIT 100''',(start,end)).fetchall()
    # Checkpoints are private persistence details. Report the last observed
    # evaluation; never extrapolate market coverage after the last harvest.
    rows = [(k,d,s,e,p,{key:value for key,value in r.items() if key != "_progress"},c)
            for k,d,s,e,p,r,c in rows]
    return dict(version=VERSION, counts=dict(counts), total=sum(n for _,n in counts),
                exitComparison=exit_comparison([row[5] for row in rows]),
                detailsLimit=100, detailsTruncated=sum(n for _,n in counts)>100,
                maxGapSeconds=MAX_GAP_SECONDS, windowSeconds=WINDOW_SECONDS, note=NOTE,
                tests=[dict(id=k, decisionId=d, startedAt=s.isoformat(), endsAt=e.isoformat(),
                            plan=p,result=r,checkedAt=c.isoformat() if c else None)
                       for k,d,s,e,p,r,c in rows])


def evaluate_lifecycle(plan, start, end, points, now, trailing=False, *, prior=None, last_price=None):
    """Frozen shadow model: stop trails by initial risk after >=1R favorable movement.
    Test old stop before updating it at the current quote. No inferred fills.
    """
    p=dict(plan);risk=abs(p.get('entry',0)-p.get('stop',0))
    result=dict(version='plan-lifecycle-v1',status='pending',complete=False,
        samples=0,maxGapSeconds=0,maxAdverseR=0.,maxFavorableR=0.,stopUpdates=0,
        finalStop=p.get('stop'),directionalR=None,modelOnly=True,
        policy='1R-Abstand ab +1R, Stop nie lockern' if trailing else 'Ursprünglicher Stop und Ziel')
    if not valid_plan(p):return {**result,'status':'invalid-plan','complete':True}
    sign=1 if p['direction']=='LONG' else -1
    elapsed=min(now,end);previous=start;seen={};peak=0;last=last_price
    if prior:
        if prior['complete']:
            return dict(prior)
        result=dict(prior)
        peak=result['maxFavorableR']
        p['stop']=result['finalStop']
    for at,price in sorted(points):
        if not start<=at<=elapsed or not isinstance(price,(int,float)) or isinstance(price,bool) or not math.isfinite(price) or price<=0:continue
        if at in seen and seen[at]!=price:return {**result,'status':'inconclusive','complete':True,'reason':'Widersprüchliche Quellenkurse'}
        seen[at]=price
    for at,price in sorted(seen.items()):
        result['samples']+=1;result['maxGapSeconds']=max(result['maxGapSeconds'],(at-previous).total_seconds());previous=at;last=price
        move=sign*(price-p['entry'])/risk;peak=max(peak,move)
        result['maxAdverseR']=max(result['maxAdverseR'],-move)
        result['maxFavorableR']=max(result['maxFavorableR'],move)
        hit='stop' if sign*(price-p['stop'])<=0 else 'target' if sign*(price-p['target'])>=0 else None
        if hit:
            result.update(status='observed-'+hit,complete=True,observedAt=at.isoformat(),observedPrice=price,firstObserved=hit,directionalR=move)
            break
        if trailing and peak>=1:
            candidate=p['entry']+sign*(peak-1)*risk
            if sign*(candidate-p['stop'])>0:
                p['stop']=candidate;result['stopUpdates']+=1;result['finalStop']=candidate
    if not result['complete']:
        result['maxGapSeconds']=max(result['maxGapSeconds'],max(0,(elapsed-previous).total_seconds()))
        if now>=end:result.update(status='no-observed-hit',complete=True,directionalR=sign*(last-p['entry'])/risk if last is not None else None)
    if result['maxGapSeconds']>MAX_GAP_SECONDS:
        result.update(status='inconclusive',directionalR=None,reason='Kurslücke über 90 Sekunden; Verlauf nicht vollständig belegt')
    return result


def exit_comparison(results):
    """Same plans, same observed paths; exclude pending or gapped outcomes."""
    paired=[]
    for result in results:
        life=result.get('lifecycle') or {}
        pair=[life.get(k) or {} for k in ('fixed','trailing')]
        if all(v.get('complete') and v.get('status') in ('observed-stop','observed-target','no-observed-hit')
               and type(v.get('directionalR')) in (int,float) and math.isfinite(v['directionalR']) for v in pair):
            paired.append(pair)
    variants={}
    for index,key in enumerate(('fixed','trailing')):
        records=[p[index] for p in paired]
        variants[key]=dict(evaluated=len(records), stops=sum(r.get('firstObserved')=='stop' for r in records),
            meanR=sum(r['directionalR'] for r in records)/len(records) if records else None,
            meanGivebackR=sum(max(0.,r.get('maxFavorableR',0)-r['directionalR']) for r in records)/len(records) if records else None)
    return dict(paired=len(paired), excluded=len(results)-len(paired), variants=variants,
                automaticRuleChange=False,
                note='Gleiche vollständig beobachtete Planverläufe; nur angezeigte Tagesdetails. '
                'Rückgabe = größte beobachtete günstige Bewegung minus Modellergebnis in R. '
                'Planversionen können überlappen; keine unabhängigen Trades, keine Produktkosten. '
                'Weniger Stopptreffer allein bedeutet keine bessere Strategie.')
