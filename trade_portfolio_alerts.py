"""Bounded read-only secondary journal notifications in the existing cycle.

No quote requests, new worker, broker orders or assumed handset delivery.
The selected single-trade device path remains unchanged.
"""
import hashlib
import json
import time

MAX_OUTBOX=8
MAX_DEVICES=16
MAX_ATTEMPTS=8
MAX_ACKS=64
MAX_SEEN=16
TTL_MS=180000


def live_alerts(items, tid, now):
    out=[]
    for item in items if isinstance(items,list) else []:
        if not isinstance(item,dict):continue
        msg=item.get('message') or {}
        d=msg.get('data') or {}
        expiry=d.get('expiresAt')
        if (d.get('tradeId')==tid and d.get('kind')=='trade' and d.get('portfolioManaged') is True
                and isinstance(expiry,int) and now<expiry<=now+TTL_MS
                and isinstance(item.get('key'),str) and len(item['key'])==64):
            out.append(item)
    return out[-MAX_OUTBOX:]


def remember(previous, tid, events, now):
    from background_push import compose_events
    items=live_alerts((previous or {}).get('portfolioOutbox'),tid,now)
    valid=[]
    for event in events:
        d=event.get('data') or {}
        expiry=d.get('expiresAt')
        if (d.get('kind')=='trade' and d.get('tradeId')==tid and d.get('riskOnly') is not True
                and d.get('test') is not True and isinstance(expiry,int) and now<expiry<=now+TTL_MS):
            valid.append(event)
    if not valid:return items
    msg=compose_events(valid)
    d=msg['data']
    d.update(portfolioManaged=True,journalManaged=True,expiresAt=min(e['data']['expiresAt'] for e in valid))
    urgent=any(e['data'].get('eventKind') in ('ko-hit','stop-hit','personal-risk','risk-exit','reversal') for e in valid)
    msg['tag']='bob-portfolio-trade-'+hashlib.sha256((tid+(':'+('urgent' if urgent else 'advisory'))).encode()).hexdigest()[:32]
    key=hashlib.sha256(json.dumps([tid,d.get('events'),d.get('generatedAt'),d.get('dataAt'),d.get('productQuoteAt'),msg['body']],
        sort_keys=True,separators=(',',':')).encode()).hexdigest()
    if not any(item['key']==key for item in items):
        items.append({'key':key,'message':msg})
    return items[-MAX_OUTBOX:]


def recipient_anchor(active, config, ids, tid):
    """Never replace/route through a manual or stale device trade."""
    cfg=config or {}
    linked=cfg.get('journalTradeId')
    current=(cfg.get('trade') or {}).get('tradeId')
    if active:
        if linked and linked==current and linked in ids and linked!=tid:
            return True,linked
        return False,None
    return (not linked and not current),None


def accepted(previous, now):
    old=(previous or {}).get('portfolioAccepted') or {}
    if not isinstance(old,dict):return {}
    return {k:v for k,v in list(old.items())[-MAX_ACKS:]
            if isinstance(k,str) and len(k)==64 and type(v) is int and now<v<=now+TTL_MS}


def annotations(previous, acks, tid, key, expiry):
    out=dict(previous or {})
    acks[key]=expiry
    out['portfolioAccepted']=dict(list(acks.items())[-MAX_ACKS:])
    seen=out.get('portfolioSeen')
    seen=[x for x in seen if isinstance(x,str) and x!=tid] if isinstance(seen,list) else []
    out['portfolioSeen']=(seen+[tid])[-MAX_SEEN:]
    out['portfolioAcceptedCount']=len(out['portfolioAccepted'])
    return out


def deliver(conn, active_ids, pending, send, log, now=None):
    """Use existing subscribed devices and original expiry, only on pending alerts.

    Primary journal-linked messages remain on their existing delivery path.
    A provider failure leaves the secondary alert pending until its original expiry.
    A provider acknowledgement is not a handset receipt.
    """
    live=now is None
    now=int(time.time()*1000) if live else now
    if len(active_ids)<2 or not pending:return 0
    rows=conn.execute("""SELECT id,subscription,active_trade,background_config,background_state
        FROM subscriptions WHERE trade_enabled=TRUE AND background_config IS NOT NULL
        ORDER BY id LIMIT 16 FOR UPDATE SKIP LOCKED""").fetchall()
    attempts=sent=0
    # Round-robin across devices per message; failed messages cannot consume
    # another trade's checkpoint. Old accepted hashes are small and expire.
    work=[(tid,item) for tid,items in pending if tid in active_ids for item in live_alerts(items,tid,now)]
    work.sort(key=lambda x:(x[1]['message']['data'].get('generatedAt') or 0,x[0]))
    checkpoints={sid:dict(previous or {}) for sid,_,_,_,previous in rows}
    changed=set()
    for tid,item in work:
        for sid,sub,active,cfg,_ in rows:
            ok,anchor=recipient_anchor(active,cfg,active_ids,tid)
            if not ok:continue
            current=checkpoints[sid];acks=accepted(current,now);key=item['key']
            if key in acks:continue
            msg=item['message'];expiry=msg['data']['expiresAt']
            # Use actual elapsed wall time after any previous push attempt.
            wall=int(time.time()*1000) if live else now
            # now is an explicit clock for deterministic tests; live caller passes None.
            if wall>=expiry:continue
            if attempts>=MAX_ATTEMPTS:break
            attempts+=1
            payload={**msg,'data':{**msg['data'],'portfolioAnchor':anchor}}
            ttl=max(1,min(180,(expiry-wall)//1000))
            try:ok=send(sub,payload,ttl) is True
            except Exception:ok=False
            if ok:
                checkpoints[sid]=annotations(current,acks,tid,key,expiry)
                changed.add(sid);sent+=1
            try:log(tid,sid,payload,'provider-accepted' if ok else 'delivery-failed',key)
            except Exception:pass
        if attempts>=MAX_ATTEMPTS:break
    for sid in changed:
        conn.execute('UPDATE subscriptions SET background_state=%s::jsonb WHERE id=%s',
                     (json.dumps(checkpoints[sid]),sid))
    return sent
