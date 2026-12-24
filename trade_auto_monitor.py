"""Start observation of a reported purchase server-side; never place orders."""
import json, threading, time
import re
from datetime import datetime, timezone
import background_push as bp
import product_trade_history as curve
import trade_workflow as workflow
import trade_protection_observation

_lock=threading.Lock()
_state={'status':'waiting','message':'Warte auf eindeutigen Kaufbeleg.','checkedAt':None}
_last=0
MAX_AUTO_ACTIVE=4
MAX_CACHED_CANDIDATES=8
_additional_last=float('-inf')

def timing(snapshot):
    purchase=snapshot.get('purchase') or {}
    started=snapshot.get('monitorStartedAt')
    if not started:return None
    try:
        from zoneinfo import ZoneInfo
        at=datetime.fromisoformat(started.replace('Z','+00:00'))
        if at.tzinfo is None:return None
        bought=workflow.receipt_clock({'executedAt':purchase.get('at'),'executedLocal':purchase.get('executedLocal')})
        delay=(at.astimezone(ZoneInfo('Europe/Zurich')).replace(tzinfo=None)-bought).total_seconds()
        return dict(startedAt=started,delaySeconds=round(max(0,delay)),timezoneAssumed=not bool(purchase.get('at')))
    except (ValueError,TypeError,KeyError):return None

def status():
    return dict(_state)

def product_reference(quote, receipt, lookup):
    isin=receipt['isin'];m=quote.get('metadata') or {};model=quote.get('productModel') or {}
    if quote.get('isin')!=isin or quote.get('productVerified') is not True or model.get('isin')!=isin or model.get('verifiedSimpleTurbo') is not True:
        raise ValueError('Produktidentität oder einfaches Turbo-Modell noch offen')
    if m.get('status')==2 or m.get('tradingHalted') is True or (m.get('underlyingType')!='SPOT' and model.get('underlying')!='XAU/USD'):
        raise ValueError('Kein aktives bestätigtes Gold-Spot-Produkt')
    # A fallback may fill missing evidence, but must never override a contradiction.
    if m.get('underlyingType') not in (None, '', 'SPOT') or model.get('underlying') not in (None, '', 'XAU/USD'):
        raise ValueError('Widersprüchlicher Gold-Spot-Basiswert')
    if m.get('direction') and model.get('direction') and m['direction']!=model['direction']:
        raise ValueError('Widersprüchliche Produktrichtung')
    currency=m.get('currency') or quote.get('currency')
    if currency!='EUR':raise ValueError('EUR-Mailbeleg passt nicht zu nativer Produktwährung')
    q=quote.get('analysisQuote') or quote
    if q.get('currency','EUR')!='EUR':raise ValueError('Referenzwährung stimmt nicht')
    when=q.get('bidAt') or q.get('quoteAt') or q.get('pointAt')
    if not when or not bp.positive(q.get('bid')):raise ValueError('Datierter Referenzkurs fehlt')
    ref=lookup(when,currency)
    if ref.get('available') is not True or ref.get('originalTime')!=when or not isinstance(ref.get('maxSkewSeconds'),(int,float)) or not 0<=ref['maxSkewSeconds']<=90:
        raise ValueError('Zeitlich passendes Gold-/FX-Paar fehlt')
    c=quote.get('conditions') or {}
    p=dict(isin=isin,currency=currency,direction=m.get('direction') or model.get('direction'),
      entry=receipt['priceEur'],quantity=receipt['quantity'],bid=q['bid'],referenceAt=when,
      source=str(q.get('source') or quote.get('source') or 'Emittentenreferenz')+' · historische Gold/FX-Zuordnung',
      goldReference=ref.get('goldReference'),fxReference=ref.get('fxReference'),fxScenario=ref.get('fxReference'),
      referenceConfirmed=True,simpleSpotTurbo=True)
    for k in ('ratio','strike','ko'):
        p[k]=(c.get(k) or {}).get('value',model.get(k,m.get(k)))
    return bp.product_model(p,p['direction'])

# The existing worker checks at most one active position, outside SQL locks.
_terminal_checks={}
def terminal_evidence(product, quote, now=None):
    """Only exact, recent, original SG terminal flags; never infer a fill."""
    now=now or datetime.now(timezone.utc)
    if not isinstance(product,dict) or not isinstance(quote,dict):return None
    isin=product.get('isin');currency=product.get('currency')
    meta=quote.get('metadata') or {}
    raw=meta.get('sgStatus')
    if (not isin or not currency or quote.get('isin')!=isin
        or quote.get('productVerified') is not True or quote.get('sourceFailure')
        or quote.get('lastSourceFailureStage') or quote.get('quoteFailureCode')
        or not str(quote.get('source') or '').startswith('Société Générale ·')
        or (meta.get('currency') or quote.get('currency'))!=currency
        or meta.get('status')!=2 or type(raw) is not int or not raw & (2|8|16|32)):
        return None
    try:
        at=datetime.fromisoformat(quote['termsCheckedAt'].replace('Z','+00:00'))
        if at.tzinfo is None or not 0<=(now-at).total_seconds()<=300:return None
    except (KeyError,ValueError,TypeError,AttributeError):return None
    return dict(isin=isin,currency=currency,source=quote['source'],
                observedAt=at.isoformat(),issuerRawStatus=raw,kind='issuer-terminal',
                settlementConfirmed=False,brokerOrder=False)

def check_active_terminal(db, tid, snapshot, quote_fetch):
    import real_trade_journal as journal
    product=snapshot.get('product') or {}
    isin=product.get('isin')
    if not isin:return False
    key=(tid,isin)
    now=time.monotonic()
    if now-_terminal_checks.get(key,float('-inf'))<120:return False
    # Keep independent active identities throttled.  Remove only expired
    # entries so alternating IDs cannot make each other bypass the interval.
    for stale,checked in list(_terminal_checks.items()):
        if now-checked>=120:_terminal_checks.pop(stale,None)
    _terminal_checks[key]=now
    try:
        quote=quote_fetch(isin)
    except Exception:
        quote={}
    trade_protection_observation.capture(tid,product,quote,int(time.time()*1000))
    evidence=terminal_evidence(product,quote)
    if not evidence:
        # A valid, current original active status needs no second request.
        meta=(quote.get('metadata') or {}) if isinstance(quote,dict) else {}
        current_active=False
        if isinstance(quote,dict) and quote.get('isin')==isin and quote.get('productVerified') is True and meta.get('status')==1 and (meta.get('currency') or quote.get('currency'))==product.get('currency') and not quote.get('sourceFailure') and not quote.get('lastSourceFailureStage'):
            try:
                at=datetime.fromisoformat(quote['termsCheckedAt'].replace('Z','+00:00'))
                current_active=at.tzinfo is not None and 0<=(datetime.now(timezone.utc)-at).total_seconds()<=120
            except (KeyError,ValueError,TypeError,AttributeError):pass
        if not current_active:
            from snaptrade_quotes import terminal_observation
            evidence=terminal_observation(product)
    if not evidence:return False
    with db() as conn:
        closed=journal.close_issuer_terminal(conn,tid,snapshot,evidence)
        if closed:conn.commit()
    if closed:_state.update(status='closed',message='Emittent bestätigt Produktende; Abrechnung noch offen.')
    return closed

def tick(db,bundle,quote_fetch=None,lookup=None):
    import real_trade_journal as journal
    from product_quotes import get_quote
    from trade_reference import historical_lookup
    quote_fetch=quote_fetch or get_quote;lookup=lookup or historical_lookup
    _state.update(status='checking',checkedAt=datetime.now(timezone.utc).isoformat(),candidateCount=None,cachedCandidateCount=None,additionalCoverage=None,coverage='bounded-distinct-receipts-cached-additional-positions-not-full-depot',activeJournalCount=None)
    with db() as conn:
        active=conn.execute('SELECT id,snapshot,count(*) OVER() FROM bob_real_trades WHERE active=TRUE ORDER BY opened_at LIMIT 1').fetchone()
    if active:
        _state.update(status='active',activeJournalCount=active[2],message='Aktive Journal-Trades registriert; primärer Originalkursabruf und vorhandene Depotbeobachtungen separat prüfen.')
        check_active_terminal(db,active[0],active[1],quote_fetch)
        if active[2]<MAX_AUTO_ACTIVE and additional_due(bundle):
            try_cached_additional(db,bundle)
        return
    with db() as conn:
        rows=conn.execute('SELECT message_id,payload FROM bob_trade_email_import ORDER BY imported_at DESC LIMIT 100').fetchall()
        records=[p.get('result') or {} for _,p in rows]
        candidates={}
        for mid,payload in rows:
            r=payload.get('result') or {}
            if workflow.eligible_purchase(r,records):
                key=r.get('orderIdDigest')
                if isinstance(key,str) and len(key)==64:candidates[key]=(mid,r)
        _state['candidateCount']=len(candidates)
        if len(candidates)!=1:
            _state.update(status='waiting',message='Kein einzelner offener Kaufbeleg für den gewöhnlichen Abruf; vorhandene Produktbeobachtungen separat prüfen.')
            if len(candidates)<=1 or not additional_due(bundle):return
            digest=None
        else:digest,(mid,receipt)=next(iter(candidates.items()))
        if digest is not None:
            tid='degiro-email-'+digest
            old=conn.execute('SELECT active,snapshot FROM bob_real_trades WHERE id=%s',(tid,)).fetchone()
            if old and not old[1].get('recordOnly'):
                _state.update(status='closed',message='Bereits abgeschlossenen Trade nicht erneut starten.');return
    if digest is None:
        try_cached_additional(db,bundle)
        return
    activate(db,bundle,mid,receipt,quote_fetch(receipt['isin']),lookup)

def activate(db,bundle,mid,receipt,quote,lookup, *, additional=False):
    import real_trade_journal as journal
    # Network and expensive analysis happen outside the database transaction.
    product=product_reference(quote,receipt,lookup)
    point=curve.calculate(product,bundle.get('spots'))
    if not point:raise ValueError('Frisches Gold-/FX-Paar für Überwachung fehlt')
    product['fxScenario']=point['fxRate']
    market=bp.analyze(bundle,{'timeframe':'15m','monitorDirection':product['direction']})
    plan=market.get('monitorPlan') or {}
    if market.get('ready') is not True or market.get('priceFresh') is not True or plan.get('direction')!=product['direction']:
        raise ValueError('Frischer geprüfter Stopp-/Zielplan fehlt')
    if not all(bp.positive(plan.get(k)) for k in ('entry','stop','target')) or not abs(plan['entry']-plan['stop'])>0:
        raise ValueError('Stopp-/Zielplan ungültig')
    if not all(bp.product_price(product,plan[k]) for k in ('entry','stop','target')):
        raise ValueError('Stopp-/Zielplan außerhalb der Produktgrenzen')
    if not curve.calculate(product,bundle.get('spots')):
        raise ValueError('Marktdaten während der Vorbereitung veraltet; erneuter Versuch folgt')
    with db() as conn:
        # Serialize against imports, and re-read receipts to catch a sale during lookup.
        conn.execute('SELECT pg_advisory_xact_lock(72143619)')
        if additional:
            current=conn.execute('SELECT id,snapshot FROM bob_real_trades WHERE active=TRUE FOR UPDATE').fetchall()
            if not distinct_slot(current,receipt['isin']):return False
            result=workflow.import_purchase(conn,{'emailReceiptId':mid,'direction':product['direction']},allow_distinct_active=True)
        else:
            if conn.execute('SELECT 1 FROM bob_real_trades WHERE active=TRUE LIMIT 1').fetchone():return False
            result=workflow.import_purchase(conn,{'emailReceiptId':mid,'direction':product['direction']})
        old=conn.execute('SELECT active,snapshot FROM bob_real_trades WHERE id=%s FOR UPDATE',(result['tradeId'],)).fetchone()
        if not old or not old[1].get('recordOnly'):return False
        now=datetime.now(timezone.utc).isoformat()
        trade=dict(old[1],active=True,recordOnly=False,dir=product['direction'],product=product,
          entry=plan['entry'],stop=plan['stop'],target=plan['target'],
          initialRisk=abs(plan['entry']-plan['stop']),monitorStartedAt=now)
        journal.handle(conn,'write',{'trade':trade,'timeframe':'15m'})
        journal.event(conn,trade['tradeId'],'server-monitor-started',
          {'at':now,'source':'Kauf-Mail + geprüfte Produkt-/Marktdaten','cachedOnly':additional,'brokerOrder':False},'server-start')
        journal.sync_devices(conn)
        conn.commit()
    _state.update(status='active',message='Überwachung automatisch auf dem Server gestartet.')
    if additional:_state.update(activeJournalCount=len(current)+1,additionalCoverage='cached-distinct-position-activated')
    return True


def additional_due(bundle):
    global _additional_last
    now=time.monotonic()
    if (bundle.get('spots') or {}).get('is_genuine_xauusd_spot') is not True or not bp.trade_monitor_open() or now-_additional_last<60:return False
    _additional_last=now
    return True

def distinct_slot(rows, isin):
    """Only distinct product identities; never merge or guess multiple fills."""
    if len(rows)>=MAX_AUTO_ACTIVE:return False
    return all((snapshot.get('product') or {}).get('isin') not in (None,'',isin)
               for _,snapshot in rows)

def bundle_reference(raw, currency, bundle, now=None):
    """Existing original Gold/FX bundle only; no historical provider request."""
    now=int(time.time()*1000) if now is None else now
    spots=bundle.get('spots') or {}
    fx=spots.get('usd_eur_meta') or {}
    stamp=trade_protection_observation.clock
    qt,gt,ft=(stamp(x) for x in (raw,spots.get('spot_price_as_of'),fx.get('fetchedAt')))
    if (currency!='EUR' or spots.get('is_genuine_xauusd_spot') is not True
            or spots.get('spot_error') or fx.get('error')
            or not all(bp.positive(x) for x in (spots.get('xaus'),fx.get('rate')))
            or any(v is None or not 0<=now-v<=90000 for v in (qt,gt,ft))
            or now-gt>60000 or max(qt,gt,ft)-min(qt,gt,ft)>60000
            or stamp(fx.get('sourceAt'))!=ft):
        return {'available':False}
    return dict(available=True,originalTime=raw,maxSkewSeconds=(max(qt,gt,ft)-min(qt,gt,ft))/1000,
                goldReference=spots['xaus'],fxReference=fx['rate'])

def cached_activation_quote(receipt, raw, now):
    if not isinstance(raw,dict) or raw.get('priceKind')!='issuer-bid-ask':return None
    meta=raw.get('metadata') or {}
    identity=dict(isin=receipt['isin'],direction=meta.get('direction') or (raw.get('productModel') or {}).get('direction'),
                  currency='EUR',entry=receipt['priceEur'],quantity=receipt['quantity'])
    pair=trade_protection_observation.validated_pair(identity,raw,now)
    if (not pair or pair['source']!=raw.get('source') or pair['bidAt']!=trade_protection_observation.clock(raw.get('bidAt'))
            or pair['askAt']!=trade_protection_observation.clock(raw.get('askAt'))):return None
    return {**raw,'analysisQuote':{k:raw.get(k) for k in ('isin','bid','ask','bidAt','askAt','currency','source')}}

def try_cached_additional(db,bundle,peek=None):
    """At most one new distinct paper monitoring plan per existing worker run."""
    if peek is None:
        from quote_runtime import peek_recent
        peek=peek_recent
    with db() as conn:
        active=conn.execute('SELECT id,snapshot FROM bob_real_trades WHERE active=TRUE').fetchall()
        rows=conn.execute('SELECT message_id,payload FROM bob_trade_email_import ORDER BY imported_at DESC LIMIT 100').fetchall()
        records=[p.get('result') or {} for _,p in rows]
        candidates={}
        for mid,payload in rows:
            r=payload.get('result') or {}
            digest=r.get('orderIdDigest')
            if not isinstance(digest,str) or not re.fullmatch(r'[0-9a-f]{64}',digest):continue
            if workflow.eligible_purchase(r,records) and distinct_slot(active,r['isin']):
                candidates.setdefault(digest,(mid,r))
        conflicts={digest for digest in candidates if any((other.get('orderIdDigest')==digest and other.get('isin')!=candidates[digest][1]['isin']) for other in records)}
        choices=[]
        bounded=[(digest,mid,r) for digest,(mid,r) in candidates.items() if digest not in conflicts][:MAX_CACHED_CANDIDATES]
        if bounded:
            existing={key:(is_active,snapshot) for key,is_active,snapshot in conn.execute(
                'SELECT id,active,snapshot FROM bob_real_trades WHERE id=ANY(%s)',
                (['degiro-email-'+digest for digest,_,_ in bounded],)).fetchall()}
            for digest,mid,r in bounded:
                old=existing.get('degiro-email-'+digest)
                if not old or (not old[0] and old[1].get('recordOnly')):choices.append((mid,r))
    _state.update(candidateCount=len(candidates),cachedCandidateCount=len(choices))
    for mid,r in choices:
        raw=cached_activation_quote(r,peek(r['isin']),int(time.time()*1000))
        if raw is None:continue
        try:
            ref=lambda when,currency:bundle_reference(when,currency,bundle)
            if activate(db,bundle,mid,r,raw,ref,additional=True):return True
        except ValueError:
            pass
        break  # At most one expensive analysis/activation attempt per cycle.
    _state['additionalCoverage']='waiting-for-original-cached-evidence'
    return False

def enqueue(db,bundle):
    global _last
    if time.monotonic()-_last<25 or not _lock.acquire(blocking=False):return
    _last=time.monotonic()
    def run():
        try:tick(db,bundle)
        except Exception as exc:
            _state.update(status='waiting-evidence',message=str(exc) if isinstance(exc,ValueError) else 'Datenabruf vorübergehend nicht verfügbar; nächster Serverversuch folgt.')
        finally:_lock.release()
    threading.Thread(target=run,name='bob-trade-autostart',daemon=True).start()
