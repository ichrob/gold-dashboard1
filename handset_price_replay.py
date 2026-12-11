"""Private, intraday screen-price estimates. No I/O, fills or order inputs."""
from collections import deque
from datetime import datetime, timezone
from math import isfinite
import re
from statistics import median
from zoneinfo import ZoneInfo

ZURICH = ZoneInfo('Europe/Zurich')
# Only input samples and *previously persisted* predictions. A restart can
# lose history and therefore miss a comparison. Never reconstruct a forecast.
_market = deque(maxlen=160)
_issued = deque(maxlen=960)
# Keep independently validated original clocks across the existing cycles.
_fx = deque(maxlen=320)
_gold = deque(maxlen=160)
WINDOW = 20 * 60_000

def stamp(s):
    if not isinstance(s, str):
        return None
    try:
        d = datetime.fromisoformat(s.replace('Z', '+00:00'))
        return int(d.timestamp()*1000) if d.utcoffset() is not None else None
    except (ValueError, OverflowError, OSError):
        return None

def pos(v):
    return type(v) in (int, float) and isfinite(v) and v > 0

def price(v):
    if not isinstance(v,str) or not re.fullmatch(r'\d{1,9}(?:[,.]\d{1,4})?',v):
        return None
    n=float(v.replace(',','.'))
    return n if pos(n) else None

def local(t):
    return datetime.fromtimestamp(t/1000, timezone.utc).astimezone(ZURICH)

def fresh(t, now, limit):
    return type(t) in (int,float) and 0 <= now-t <= limit

def market_observations(spots, now):
    g, gt = spots.get('xaus'), stamp(spots.get('spot_price_as_of'))
    gold = None
    if (spots.get('is_genuine_xauusd_spot') is True and not spots.get('spot_error')
            and pos(g) and fresh(gt,now,60000)):
        gold = dict(gold=g,goldAt=gt)
    fx=[]
    for c,k in [('EUR','usd_eur_meta'),('CHF','usd_chf_meta')]:
        native=spots.get(k) or {}
        pair=(spots.get('researchFxPairs') or {}).get(c) or {}
        choices=[native]
        if pair.get('researchOnly') is True and pair.get('tradeApproved') is False and pair.get('source') in ('exchangerate.dev','biquote'):
            choices.append(pair)
        for v in choices:
            ft=stamp(v.get('fetchedAt'))
            if not v.get('error') and pos(v.get('rate')) and fresh(ft,now,60000):
                fx.append((c,dict(fx=v['rate'],fxAt=ft)))
    return gold,fx

def markets(spots, now):
    g,fx=market_observations(spots,now)
    if not g:return {}
    out={}
    for c,v in fx:
        if abs(v['fxAt']-g['goldAt'])<=15000 and (c not in out or v['fxAt']>out[c]['fxAt']):
            out[c]=dict(g,**v)
    return out

def remember_markets(spots,now):
    """Join only previously observed original timestamps, never invented clocks.

    Cross-cycle joining does not broaden the 15s skew, 60s current freshness,
    or screen window. No current estimate when the current spot is invalid.
    """
    g,fx=market_observations(spots,now)
    if g and g not in _gold:_gold.append(g)
    for p in fx:
        if p not in _fx:_fx.append(p)
    def add(c,gg,v):
        if abs(gg['goldAt']-v['fxAt'])<=15000:
            p=(c,dict(gg,**v))
            if p not in _market:_market.append(p)
    # A later receipt may complete an original-time pair, but it cannot create
    # a prior forecast. advance() compares only already-issued predictions.
    if g:
        for c,v in _fx:
            if fresh(v['fxAt'],now,WINDOW):add(c,g,v)
    for c,v in fx:
        for gg in _gold:
            if fresh(gg['goldAt'],now,WINDOW):add(c,gg,v)
    out=markets(spots,now)
    if g:
        for c,v in _fx:
            if (c in {cc for cc,_ in fx} and fresh(v['fxAt'],now,60000)
                    and abs(v['fxAt']-g['goldAt'])<=15000
                    and (c not in out or v['fxAt']>out[c]['fxAt'])):
                out[c]=dict(g,**v)
    return out

def screen(obs, now):
    f=obs.get('fields') or {}
    t=stamp(obs.get('observedAt'))
    if obs.get('code') not in ('COMPLETE','PARTIAL') or obs.get('researchOnly') is not True or obs.get('terminalAtAudit') or not fresh(t,now,14*3600000):
        return None
    if local(t).date()!=local(now).date() or f.get('Hinweis') in ('Handel eingeschränkt','Kurse verzögert') or f.get('Kursstatus'):
        return None
    b,a=price(f.get('Geld')),price(f.get('Brief'))
    venue=f.get('Handelsplatz')
    if not b or not a or a<b or not isinstance(venue,str) or not venue.strip() or f.get('Währung') not in ('EUR','CHF'):
        return None
    qt=stamp(obs.get('sourceTime'))
    if qt is not None and fresh(qt,t,60000):
        quality='source-time'
        lo,hi=max(qt-15000,0),qt
    elif obs.get('sourceTime') is None and obs.get('displayTimePrecision')=='minute':
        # This is deliberately provisional. Agreement with the local capture
        # minute does not prove the broker timezone or the quote second.
        if f.get('Anzeigezeit')!=local(t).strftime('%d/%m/%Y %H:%M'):
            return None
        quality='unconfirmed-display-minute'
        lo,hi=(t//60000)*60000,t
    else:
        return None
    return dict(at=t,lo=lo,hi=hi,bid=b,ask=a,currency=f['Währung'],
                venue=venue.strip(),timeQuality=quality)

def contract(row,q,now):
    q=q or {}
    m=q.get('productModel') or {}
    meta=q.get('metadata') or {}
    c=meta.get('currency')
    if (row.get('state') in ('terminated','excluded-factor') or q.get('terminated') or q.get('sourceDisabled')
        or q.get('sourceFailure') or q.get('quoteFailureCode')=='TERMINATED' or q.get('productVerified') is not True
        or meta.get('status')!=1 or meta.get('tradingHalted') or m.get('verifiedSimpleTurbo') is not True
        or m.get('underlying')!='XAU/USD' or meta.get('underlyingType')!='SPOT'
        or m.get('isin')!=row['isin'] or q.get('isin')!=row['isin'] or c not in ('EUR','CHF')
        or row.get('direction')!=m.get('direction') or m.get('direction') not in ('LONG','SHORT')
        or not all(pos(m.get(k)) for k in ('ratio','strike','ko'))
        or (stamp(m.get('tradingEndAt')) or 0)<=now
        or (row.get('fieldRecovery') or {}).get('unresolvedConflicts')):
        return None
    return [row['isin'],c,m['direction'],m['ratio'],m['strike'],m['ko']]

def intrinsic(key,s):
    sign=1 if key[2]=='LONG' else -1
    return sign*(s['gold']-key[4])*key[3]*s['fx'] if sign*(s['gold']-key[5])>0 else 0

def offsets(samples):
    # Train on earlier signed errors; evaluate each side on later, independent
    # observations. No cent-minimizing adjustment from an approximate minute.
    if len(samples)<10:
        return (0,0)
    cut=len(samples)*2//3
    out=[]
    for j in (1,2):
        delta=median(x[j] for x in samples[:cut])
        valid=samples[cut:]
        raw=sum(abs(x[j]) for x in valid)
        fixed=sum(abs(x[j]-delta) for x in valid)
        out.append(delta if fixed<.9*raw and abs(delta)<=.03*median(x[j+2] for x in samples[:cut]) else 0)
    return out

def advance(row,q,s,now,last,pool,issued):
    k=contract(row,q,now)
    base=dict(state='missing-contract',researchOnly=True,executable=False)
    # Transient source failures suppress the estimate, but do not erase a
    # same-session anchor. A terminal contract never keeps a usable anchor.
    latent=last.get('_held') or last
    if not k:
        if row.get('state') in ('terminated','excluded-factor') or (q or {}).get('terminated'):
            return base
        if latent.get('_koDay')==local(now).date().isoformat():
            return dict(base,_held=latent)
        held=latent.get('anchor') or {}
        if held.get('at') and local(held['at']).date()==local(now).date():
            return dict(base,_held={f:latent[f] for f in ('_key','anchor','comparison','_samples') if f in latent})
        return base
    last=latent
    if last.get('_koKey')==k and last.get('_koDay')==local(now).date().isoformat():return last
    if s and intrinsic(k,s)<=0:
        return dict(base,state='barrier-or-strike-reached',_koKey=k,_koDay=local(now).date().isoformat())
    c=k[1]
    old=last if last.get('_key')==k else {}
    anchor=old.get('anchor')
    if anchor and local(anchor['at']).date()!=local(now).date():
        anchor=None
        old={}
    samples=list(old.get('_samples') or [])[-24:]
    result=dict(base,_key=k,currency=c,state='waiting-for-aligned-screen',
                comparison=old.get('comparison'),_samples=samples)
    ob=screen(row.get('handsetObservation') or {},now)
    if ob and anchor and ob['at']>anchor['at'] and (ob['venue']!=anchor['venue'] or ob['currency']!=c):
        anchor=None
        samples=[]
        result.update(comparison=None,_samples=[])
    if ob and ob['currency']==c and (not anchor or ob['at']>anchor['at']):
        matched=[v for cc,v in pool if cc==c and
                 all(ob['lo']<=v[f]<=ob['hi'] for f in ('goldAt','fxAt')) and intrinsic(k,v)>0]
        if matched:
            m=max(matched,key=lambda v:(min(v['goldAt'],v['fxAt']),max(v['goldAt'],v['fxAt'])))
            prior=[p for p in issued if p.get('_key')==k and p['anchor']['venue']==ob['venue']
                   and p['anchor']['at']<ob['lo'] and ob['lo']<=p['issuedAt']<ob['hi']
                   and all(ob['lo']<=p[f]<=ob['hi'] for f in ('goldAt','fxAt'))]
            if prior:
                p=max(prior,key=lambda v:v['issuedAt'])
                exact=ob['timeQuality']==p['timeQuality']=='source-time'
                result['comparison']=dict(at=ob['at'],forecastAt=p['issuedAt'],currency=c,
                    bidErrorCents=round(100*(ob['bid']-p['bid']),4),
                    askErrorCents=round(100*(ob['ask']-p['ask']),4),
                    quality='source-window' if exact else 'approximate-minute',
                    forecastBid=p['bid'],forecastAsk=p['ask'],observedBid=ob['bid'],observedAsk=ob['ask'])
                if exact and (not samples or ob['at']>samples[-1][0]):
                    samples.append([ob['at'],ob['bid']-p['_rawBid'],ob['ask']-p['_rawAsk'],p['_rawBid'],p['_rawAsk']])
            if anchor and anchor['venue']!=ob['venue']:
                samples=[]
                result['comparison']=None
            anchor=dict(ob,**m)
    if not anchor:return result
    result.update(anchor=anchor,timeQuality=anchor['timeQuality'],_samples=samples[-24:],state='waiting-for-market')
    if not s or min(s['goldAt'],s['fxAt'])<max(anchor['goldAt'],anchor['fxAt']):return result
    v=intrinsic(k,s)
    if v<=0:return dict(base,state='barrier-or-strike-reached')
    delta=v-intrinsic(k,anchor)
    b,a=anchor['bid']+delta,anchor['ask']+delta
    if not pos(b) or not pos(a):return result
    db,da=offsets(samples) if anchor['timeQuality']=='source-time' else (0,0)
    if b+db<=0 or a+da<b+db:db=da=0
    return dict(result,**s,state='estimated',issuedAt=now,bid=round(b+db,6),ask=round(a+da,6),
                _rawBid=b,_rawAsk=a,adjusted=bool(db or da))

def attach(result,previous,rows,quotes,spots,now):
    for i in (previous.get('items') or [])[:12]:
        p=i.get('screenPrice') or {}
        if p.get('state')=='estimated' and fresh(p.get('issuedAt'),now,WINDOW):
            # Multiple reads of one result are harmless. Keep at most one entry per tick/ISIN.
            if not any(v['issuedAt']==p['issuedAt'] and v['_key']==p['_key'] for v in list(_issued)[-12:]):
                _issued.append({k:p[k] for k in ('issuedAt','goldAt','fxAt','_key','bid','ask',
                    'timeQuality','_rawBid','_rawAsk')} | {'anchor':{k:p['anchor'][k] for k in ('venue','at')}})
    by_id={i['isin']:i for i in (previous.get('items') or [])[:12] if i.get('isin')}
    obs={r['isin']:r for r in rows}
    latest=remember_markets(spots,now)
    pool=[(c,v) for c,v in _market if fresh(v['goldAt'],now,WINDOW)]
    forecasts=[v for v in _issued if fresh(v['issuedAt'],now,WINDOW)]
    for i in result.get('items',[]):
        isin=i.get('isin')
        if isin not in obs:continue
        q=quotes.get(isin) or {}
        i['screenPrice']=advance(obs[isin],q,latest.get((q.get('metadata') or {}).get('currency')),
            now,by_id.get(isin,{}).get('screenPrice') or {},pool,forecasts)
