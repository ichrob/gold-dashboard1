"""Append-only real trade observations. Never executes orders or infers fills."""
import json,time,hashlib,math,re
from datetime import datetime, timezone
from zoneinfo import ZoneInfo
import background_push
import product_trade_history
import trade_risk_review
import trade_completion_notice
import trade_protection_context
import trade_holiday_review
import trade_portfolio_alerts
import trade_protection_observation

def cached_stop_view(item, stored, quote, now):
    """Expose only the existing cached comparison; no provider or SQL reads."""
    product = item.get('snapshot', {}).get('product')
    ident = trade_protection_observation.identity(product)
    trade = stored.get('trade') or {}
    view = stored.get('cachedStopReview') or {}
    retrieved = view.get('retrievedAt')
    at = quote.get('dataAt')
    if (not ident or item.get('active') is not True or trade.get('tradeId') != item.get('id')
            or trade_protection_observation.identity(trade.get('product')) != ident
            or quote.get('identity') != ident or quote.get('tradeId') != item.get('id')
            or quote.get('status') != 'observed-gross-only' or quote.get('brokerVerified') is not False
            or not background_push.positive(at) or not 0 <= now-at <= 90000
            or view.get('status') != 'cached-unverified-stop-comparison'
            or view.get('brokerVerified') is not False or view.get('activeStopVerified') is not False
            or view.get('currency') != ident[2] or not background_push.positive(view.get('cachedStop'))
            or not background_push.positive(view.get('modelStop')) or not background_push.positive(retrieved)
            or not 0 <= now-retrieved <= 21600000):
        return None
    return {**{k:view[k] for k in ('status','brokerVerified','activeStopVerified','currency',
                                   'cachedStop','modelStop','retrievedAt')},
            'productQuoteAt':at}


def init(conn):
    conn.execute('''CREATE TABLE IF NOT EXISTS bob_real_trades (
      id TEXT PRIMARY KEY, opened_at TIMESTAMPTZ NOT NULL DEFAULT now(),
      updated_at TIMESTAMPTZ NOT NULL DEFAULT now(), active BOOLEAN NOT NULL,
      snapshot JSONB NOT NULL, settings JSONB NOT NULL, state JSONB NOT NULL DEFAULT '{}')''')
    conn.execute('''CREATE TABLE IF NOT EXISTS bob_real_trade_events (
      seq BIGSERIAL PRIMARY KEY, trade_id TEXT NOT NULL REFERENCES bob_real_trades(id),
      recorded_at TIMESTAMPTZ NOT NULL DEFAULT now(), kind TEXT NOT NULL,
      dedup TEXT UNIQUE NOT NULL, payload JSONB NOT NULL)''')
    conn.execute('CREATE INDEX IF NOT EXISTS bob_real_trade_events_trade ON bob_real_trade_events(trade_id,seq)')
    trade_completion_notice.init(conn)
    product_trade_history.init(conn)
    import product_comparison_worker
    product_comparison_worker.init(conn)
    import product_list_study
    product_list_study.init(conn)

def event(conn,trade_id,kind,payload,key=None):
    if not trade_id:return
    raw=json.dumps(payload,sort_keys=True,ensure_ascii=False,allow_nan=False)
    dedup=hashlib.sha256((trade_id+'|'+kind+'|'+(key or raw)).encode()).hexdigest()
    conn.execute('''INSERT INTO bob_real_trade_events(trade_id,kind,dedup,payload)
      SELECT id,%s,%s,%s::jsonb FROM bob_real_trades WHERE id=%s ON CONFLICT(dedup) DO NOTHING''',
      (kind,dedup,raw,trade_id))

def record_purchase(conn,t):
    """Persist a confirmed purchase independently of the monitoring model."""
    if t.get('active') or t.get('test'):raise ValueError('Kauferfassung aktiviert keine Überwachung')
    p=t.get('product') or {};e=t.get('purchase') or {}
    currency=p.get('currency','EUR')
    if currency not in ('EUR','CHF'):raise ValueError('Produktwährung muss EUR oder CHF sein')
    isin=str(p.get('isin','')).upper()
    if not re.fullmatch(r'[A-Z]{2}[A-Z0-9]{9}[0-9]',isin):raise ValueError('ISIN fehlt')
    if t.get('dir') not in ('LONG','SHORT'):raise ValueError('Richtung fehlt')
    for k in ('entry','quantity'):
        v=p.get(k)
        if isinstance(v,bool) or not isinstance(v,(int,float)) or not math.isfinite(v) or v<=0:raise ValueError('Kaufkurs und Stückzahl fehlen')
    if not float(p['quantity']).is_integer():raise ValueError('Ganzzahlige Stückzahl erforderlich')
    tx=str(e.get('transactionId',''))
    if not re.fullmatch(r'[A-Za-z0-9-]{1,80}',tx):raise ValueError('Transaktions-ID fehlt')
    at=datetime.fromisoformat(str(e.get('at','')).replace('Z','+00:00'))
    if at.tzinfo is None:raise ValueError('Kaufzeit benötigt Zeitzone')
    for k in ('feesCHF','totalCHF'):
        v=e.get(k)
        if isinstance(v,bool) or not isinstance(v,(int,float)) or not math.isfinite(v) or v<0:raise ValueError('CHF-Beträge fehlen')
    tid='degiro-purchase-'+tx
    snapshot={'tradeId':tid,'active':False,'recordOnly':True,'dir':t['dir'],
      'product':{'isin':isin,'currency':currency,'entry':p['entry'],'quantity':p['quantity']},
      'purchase':{'transactionId':tx,'at':at.isoformat(),'feesCHF':e['feesCHF'],'totalCHF':e['totalCHF'],
      'source':'Vom Nutzer bestätigte DEGIRO-Ausführung'},'monitoringStatus':'pending-evidence'}
    previous=conn.execute('SELECT active,snapshot FROM bob_real_trades WHERE id=%s FOR UPDATE',(tid,)).fetchone()
    if previous:
        if previous[1]!=snapshot:raise ValueError('Transaktion bereits gespeichert; abweichende Daten nicht überschrieben')
        return {'ok':True,'tradeId':tid,'recordOnly':True,'duplicate':True}
    inserted=conn.execute("""INSERT INTO bob_real_trades(id,active,snapshot,settings)
      VALUES(%s,FALSE,%s::jsonb,%s::jsonb) ON CONFLICT DO NOTHING RETURNING id""",
      (tid,json.dumps(snapshot),json.dumps({'timeframe':'15m','trade':None}))).fetchone()
    if not inserted:raise ValueError('Transaktion wurde gleichzeitig gespeichert; bitte neu laden')
    event(conn,tid,'purchase-recorded',snapshot)
    return {'ok':True,'tradeId':tid,'recordOnly':True}


def validate_settlement(raw, execution):
    """Actual broker receipt values; observations remain separate and immutable."""
    if not isinstance(raw,dict) or not execution:raise ValueError('Abrechnung benötigt Ausführungswerte')
    out={}
    for k in ('purchaseTransactionId','saleTransactionId'):
        v=str(raw.get(k,''))
        if not re.fullmatch(r'[A-Za-z0-9-]{1,80}',v):raise ValueError('Transaktions-ID fehlt')
        out[k]=v
    for k in ('purchasedAt','soldAt'):
        dt=datetime.fromisoformat(str(raw.get(k,'')).replace('Z','+00:00'))
        if dt.tzinfo is None:raise ValueError('Ausführungszeit benötigt Zeitzone')
        out[k]=dt.isoformat()
    if datetime.fromisoformat(out['soldAt'])<datetime.fromisoformat(out['purchasedAt']):raise ValueError('Verkauf vor Kauf')
    for k in ('purchaseTotalCHF','saleTotalCHF','purchaseFeesCHF','saleFeesCHF','purchaseFX','saleFX'):
        v=raw.get(k)
        if isinstance(v,bool) or not isinstance(v,(int,float)) or not math.isfinite(v) or v<0 or (k.endswith('FX') and v==0):raise ValueError('Ungültige CHF-Abrechnung')
        out[k]=v
    if raw.get('exitReason') not in ('stop-loss-user-confirmed','manual','other'):raise ValueError('Ausstiegsgrund fehlt')
    out['exitReason']=raw['exitReason']
    out['source']='DEGIRO-Bestätigungen, vom Nutzer zur Dokumentation freigegeben'
    out['netCHF']=round(out['saleTotalCHF']-out['purchaseTotalCHF'],2)
    out['holdingSeconds']=(datetime.fromisoformat(out['soldAt'])-datetime.fromisoformat(out['purchasedAt'])).total_seconds()
    out['feesEURMethod']='CHF-Kosten je Abrechnung mit deren EUR/CHF-Kurs umgerechnet'
    expected=out['purchaseFeesCHF']*out['purchaseFX']+out['saleFeesCHF']*out['saleFX']
    if abs(expected-execution['feesEUR'])>0.0001:raise ValueError('EUR-Kosten passen nicht zur CHF-Abrechnung')
    return out

def settled_purchase(purchase, closed):
    """DEGIRO execution IDs and order IDs differ; require exact receipt values."""
    receipt=closed.get('settlement') or {}
    buy=purchase.get('purchase') or {}
    if buy.get('transactionId')==receipt.get('purchaseTransactionId'):return True
    product=purchase.get('product') or {};sold=closed.get('product') or {}
    return bool(receipt) and all(product.get(k)==sold.get(k) for k in ('isin','entry','quantity')) and buy.get('at')==receipt.get('purchasedAt') and buy.get('feesCHF')==receipt.get('purchaseFeesCHF') and buy.get('totalCHF')==receipt.get('purchaseTotalCHF')

def confirmed_screenshot_sale(conn, payload):
    """Manually confirmed screenshot evidence closes ONE matching live trade.

    This is a read-only broker integration: never infer a fill from model prices.
    No image bytes are stored, only a user-supplied SHA256 for audit.
    """
    from trade_workflow import receipt_clock
    if payload.get('userConfirmed') is not True:
        raise ValueError('DEGIRO-Ausführung muss ausdrücklich bestätigt werden')
    tid=payload.get('tradeId')
    sale=payload.get('sale') or {}
    if not isinstance(tid,str) or not 1<=len(tid)<=100 or not isinstance(sale,dict):
        raise ValueError('Trade-ID oder Verkaufsbeleg fehlt')
    row=conn.execute('SELECT active,snapshot FROM bob_real_trades WHERE id=%s FOR UPDATE',(tid,)).fetchone()
    if not row or row[0] is not True:
        raise ValueError('Kein passender aktiver Trade: niemals automatisch erneut schließen')
    snapshot=dict(row[1]); product=snapshot.get('product') or {}
    currency=product.get('currency','EUR')
    if currency not in ('EUR','CHF'):
        raise ValueError('Produktwährung nicht unterstützt')
    if sale.get('side')!='SELL' or sale.get('isin')!=product.get('isin'):
        raise ValueError('Verkauf/ISIN stimmt nicht mit dem aktiven Trade überein')
    quantity=sale.get('quantity')
    if type(quantity) is not int or quantity<=0 or quantity!=product.get('quantity'):
        raise ValueError('Nur vollständiger Verkauf der bestätigten Stückzahl zulässig')
    tx=str(sale.get('transactionId',''))
    if not re.fullmatch(r'[A-Za-z0-9-]{1,80}',tx):
        raise ValueError('DEGIRO-Transaktionsnummer fehlt')
    image_hash=str(sale.get('imageSha256',''))
    if not re.fullmatch(r'[0-9a-f]{64}',image_hash):
        raise ValueError('Original-Screenshot und SHA256-Nachweis fehlen')
    # Transaction IDs across all previous sales cannot be reassigned.
    duplicate=conn.execute("""SELECT id FROM bob_real_trades
      WHERE snapshot->'exitReceipt'->>'transactionId'=%s LIMIT 1""",(tx,)).fetchone()
    if duplicate:
        raise ValueError('Dieser DEGIRO-Verkaufsbeleg wurde bereits verbucht')
    try:
        at=receipt_clock(sale)
    except (ValueError,KeyError,TypeError) as exc:
        raise ValueError('DEGIRO-Verkaufszeit nicht eindeutig lesbar') from exc
    now=datetime.now(ZoneInfo('Europe/Zurich')).replace(tzinfo=None)
    if at > now or at.year < 2020:
        raise ValueError('Ungültiger oder zukünftiger Ausführungszeitpunkt')
    buy=(snapshot.get('purchase') or {})
    try:
        if buy.get('at'):
            purchase_at=datetime.fromisoformat(str(buy['at']).replace('Z','+00:00'))
            if purchase_at.tzinfo is None:
                raise ValueError('Kaufbelegzeit ohne Zeitzone')
            buy_at=purchase_at.astimezone(ZoneInfo('Europe/Zurich')).replace(tzinfo=None)
        elif buy.get('executedLocal'):
            buy_at=receipt_clock(buy)
        else:
            buy_at=None
    except (ValueError,KeyError,TypeError) as exc:
        raise ValueError('Gespeicherte Kaufzeit unklar; Verkauf nicht automatisch zuordnen') from exc
    if buy_at is not None and at<=buy_at:
        raise ValueError('Verkauf muss zeitlich nach bestätigtem Kauf erfolgen')
    p=trade_risk_review.number(sale.get('price'),'Verkaufskurs')
    value=trade_risk_review.number(sale.get('saleValueCHF'),'Bruttoerlös CHF')
    fees=trade_risk_review.number(sale.get('feesCHF'),'Verkaufsgebühren CHF',True)
    net=trade_risk_review.number(sale.get('saleNetCHF'),'Nettoerlös CHF',True)
    if abs(value-fees-net)>0.025:
        raise ValueError('CHF-Nettoerlös passt nicht zu Bruttoerlös minus Gebühren')
    if currency=='EUR':
        fx=trade_risk_review.number(sale.get('eurPerCHF'),'DEGIRO-Umrechnungskurs')
        if abs(p*quantity/fx-value)>0.045:
            raise ValueError('EUR-Kurs, Anzahl, Umrechnung und CHF-Bruttoerlös widersprechen sich')
    elif abs(p*quantity-value)>0.045:
        raise ValueError('CHF-Produktkurs und CHF-Bruttoerlös widersprechen sich')
    receipt={'side':'SELL','isin':product['isin'],'quantity':quantity,'price':p,
        'productCurrency':currency,'saleValueCHF':value,'feesCHF':fees,
        'saleNetCHF':net,'transactionId':tx,'executedLocal':sale['executedLocal'],
        'imageSha256':image_hash,'eurPerCHF':sale.get('eurPerCHF') if currency=='EUR' else None,
        'source':'Vom Nutzer bestätigter DEGIRO-Screenshot, nicht unabhängig geprüft',
        'exitReason':sale.get('exitReason') if sale.get('exitReason') in
          ('stop-loss-user-confirmed','manual','other') else 'other'}
    snapshot.update(active=False,closedAt=datetime.now(timezone.utc).isoformat(),
                    exitReceipt=receipt,closureSource='confirmed-screenshot',
                    monitoringStatus='closed')
    # Do not fabricate total buy cost, FX or a precise realized net when missing.
    if type(product.get('entry')) in (float,int) and product['entry']>0:
        snapshot['actualExecution']={'entry'+currency:product['entry'],
           'exit'+currency:p,'quantity':quantity,
           'gross'+currency:round((p-product['entry'])*quantity,2),
           'source':receipt['source']}
    review=trade_risk_review.evaluation(snapshot)
    snapshot['evaluation']=review
    conn.execute("""UPDATE bob_real_trades SET active=FALSE,snapshot=%s::jsonb,
      settings=jsonb_set(settings,'{trade}','null'::jsonb),
      state=state-'trade',updated_at=now() WHERE id=%s""",
      (json.dumps(snapshot),tid))
    event(conn,tid,'sale-screenshot-monitoring-closed',receipt,tx)
    event(conn,tid,'trade-evaluated',review,'screenshot-sale-'+tx)
    sync_devices(conn)
    return {'ok':True,'tradeId':tid,'closed':True,'evaluation':review}


def handle(conn,action,payload):
    if action=='write' and payload.get('stopConfirmation') is not None:
        from trade_stop_review import confirm
        return confirm(conn,payload['stopConfirmation'])
    if action=='curve':return product_trade_history.read(conn,payload.get('tradeId'))
    if action=='risk':return {'ok':True,'review':trade_risk_review.preview(payload.get('plan'))}
    if action=='confirm-sale':return confirmed_screenshot_sale(conn,payload)
    if action=='write' and payload.get('emailReceiptId'):
        from trade_workflow import import_purchase
        return import_purchase(conn,payload)
    if action=='write':
        t=payload.get('trade') or {}
        if t.get('recordOnly') is True:return record_purchase(conn,t)
        if t.get('test'):raise ValueError('Probelauf ist kein echter Trade')
        tid=t.get('tradeId')
        if not isinstance(tid,str) or not 1<=len(tid)<=100:raise ValueError('Trade-ID fehlt')
        active=t.get('active') is True
        execution=t.get('actualExecution')
        if execution is not None:
            if not isinstance(execution,dict) or active:raise ValueError('Ausführung erst nach Beendigung erfassen')
            currency=(t.get('product') or {}).get('currency','EUR')
            if currency not in ('EUR','CHF'):raise ValueError('Produktwährung fehlt')
            keys=('entry'+currency,'exit'+currency,'quantity','fees'+currency)
            for k in keys:
                v=execution.get(k)
                if isinstance(v,bool) or not isinstance(v,(int,float)) or not math.isfinite(v) or (v<0 if k.startswith('fees') else v<=0):raise ValueError('Ungültige Ausführungswerte in Produktwährung')
            execution={k:execution[k] for k in keys}
            execution['net'+currency]=(execution['exit'+currency]-execution['entry'+currency])*execution['quantity']-execution['fees'+currency]
            execution['source']='Vom Nutzer erfasst, nicht mit DEGIRO abgeglichen'
            t={**t,'actualExecution':execution}
        snapshot={k:t.get(k) for k in ('tradeId','active','dir','entry','stop','target','initialRisk','product','monitorStartedAt','closedAt','closeGoldReference','actualExecution','purchase','settlement')}
        settings=background_push.config({'timeframe':payload.get('timeframe','15m'),'trade':{**snapshot,'active':True,'instrument':'XAU/USD'} if active else None})
        previous=conn.execute('SELECT active,snapshot FROM bob_real_trades WHERE id=%s FOR UPDATE',(tid,)).fetchone()
        if previous and previous[1].get('product') and (previous[1]['product'].get('currency','EUR')!=(snapshot.get('product') or {}).get('currency','EUR')):
            raise ValueError('Produktwährung eines gespeicherten Trades darf nicht geändert werden')
        if previous and previous[0] and active:
            old_identity=trade_protection_observation.identity(previous[1].get('product'))
            new_identity=trade_protection_observation.identity(snapshot.get('product'))
            if (previous[1].get('dir') and previous[1]['dir']!=snapshot.get('dir')) or (old_identity is not None and old_identity!=new_identity):
                raise ValueError('Aktive Trade-Identität darf nicht ohne Kauf-/Verkaufsabgleich geändert werden')
        if t.get('settlement') is not None:
            if active:raise ValueError('Abrechnung nur für geschlossenen Trade')
            if (snapshot.get('product') or {}).get('currency','EUR')!='EUR':raise ValueError('Für CHF-Produkte die native CHF-Ausführung erfassen')
            snapshot['settlement']=validate_settlement(t['settlement'],snapshot.get('actualExecution'))
        elif previous and previous[1].get('settlement'):
            snapshot['settlement']=previous[1]['settlement']
        if previous and previous[1].get('actualExecution') and not snapshot.get('actualExecution'):snapshot['actualExecution']=previous[1]['actualExecution']
        if previous and not previous[0] and active:
            old=previous[1]
            if not old.get('recordOnly'):raise ValueError('Geschlossener Trade darf nicht erneut geöffnet werden')
            closed=conn.execute("SELECT snapshot FROM bob_real_trades WHERE active=FALSE AND snapshot->'settlement' IS NOT NULL").fetchall()
            if any(settled_purchase(old,row[0]) for row in closed):
                raise ValueError('Dieser Kauf ist bereits durch einen bestätigten Verkauf abgeschlossen')
            if (old.get('product') or {}).get('currency','EUR')!=(t.get('product') or {}).get('currency','EUR') or old.get('dir')!=t.get('dir') or any((old.get('product') or {}).get(k)!=(t.get('product') or {}).get(k) for k in ('isin','entry','quantity')):
                raise ValueError('Überwachung passt nicht zum gespeicherten Kauf')
            snapshot['purchase']=old.get('purchase')
            # Bind acquisition cost to the exact activated receipt identity.
            # Never trust a newly submitted cost identity from an active device.
            snapshot['purchaseIdentity']=trade_protection_observation.identity(snapshot.get('product'))
        if previous and previous[1].get('purchase'):snapshot['purchase']=previous[1]['purchase']
        if previous and previous[1].get('purchaseIdentity'):
            snapshot['purchaseIdentity']=previous[1]['purchaseIdentity']
        if previous and previous[1].get('terminalEvidence'):
            for key in ('terminalEvidence','closureSource','monitoringStatus','closedAt'):
                snapshot[key]=previous[1].get(key)
        if previous and previous[1].get('exitReceipt'):
            snapshot['exitReceipt']=previous[1]['exitReceipt']
            snapshot['closedAt']=previous[1].get('closedAt')
        if previous and previous[0] and active and previous[1].get('dir')==snapshot['dir']:
            old_stop=previous[1].get('stop')
            if background_push.positive(old_stop):snapshot['stop']=(max if snapshot['dir']=='LONG' else min)(old_stop,snapshot['stop'])
            old_target=previous[1].get('target')
            if background_push.positive(old_target):
                snapshot['target']=(max if snapshot['dir']=='LONG' else min)(old_target,snapshot['target']) if background_push.positive(snapshot['target']) else old_target
        if active:
            settings['trade']['stop']=snapshot['stop']
            settings['trade']['target']=snapshot['target']
        conn.execute('''INSERT INTO bob_real_trades(id,active,snapshot,settings) VALUES(%s,%s,%s::jsonb,%s::jsonb)
          ON CONFLICT(id) DO UPDATE SET active=excluded.active,snapshot=excluded.snapshot,settings=excluded.settings,updated_at=now()''',
          (tid,active,json.dumps(snapshot),json.dumps(settings)))
        event(conn,tid,'trade-opened' if not previous else 'trade-closed-in-bob' if previous[0] and not active else 'trade-updated',snapshot)
        if not active:
            review=trade_risk_review.evaluation(snapshot)
            event(conn,tid,'trade-evaluated',review,'trade-review-'+str(tid))
        if isinstance(payload.get('event'),dict):event(conn,tid,'browser-event',payload['event'])
        if not active:sync_devices(conn)
        return {'ok':True,'tradeId':tid}
    if action=='read':
        recover_closed_settlements(conn)
        tid=payload.get('tradeId');before=payload.get('before')
        trades=conn.execute('SELECT id,opened_at,updated_at,active,snapshot FROM bob_real_trades ORDER BY opened_at DESC LIMIT 100').fetchall()
        import trade_auto_monitor
        result={'automaticMonitor':trade_auto_monitor.status(),'trades':[dict(id=i,openedAt=o.isoformat(),updatedAt=u.isoformat(),active=a,snapshot=s) for i,o,u,a,s in trades]}
        for row in result['trades']:
            row['monitorTiming']=trade_auto_monitor.timing(row['snapshot'])
            if not row['active']:
                row['evaluation']=row['snapshot'].get('evaluation') or trade_risk_review.evaluation(row['snapshot'])
        settled=[item['snapshot'] for item in result['trades'] if not item['active'] and item['snapshot'].get('settlement')]
        for item in result['trades']:
            if item['snapshot'].get('recordOnly') and any(settled_purchase(item['snapshot'],closed) for closed in settled):
                item['snapshot']={**item['snapshot'],'consumed':True}
        states={i:s for i,s in conn.execute('SELECT id,state FROM bob_real_trades WHERE active=TRUE').fetchall()}
        now_ms=int(time.time()*1000)
        session_open=bool(states) and background_push.trade_monitor_open(now_ms)
        for item in result['trades']:
            if item['active']:
                selected=device_plan({},False,{item['id']:({'trade':item['snapshot']},states.get(item['id']) or {})})
                if selected:item['snapshot']=selected[0]['trade']
                # Reuse the already loaded active state. A stale calculation
                # is never displayed as current; no new query or live fetch.
                stored=states.get(item['id']) or {}
                review=stored.get('exitProtectionEvidence') or {}
                cost=stored.get('acquisitionEvidence') or {}
                if (session_open and review.get('status')=='observed-model-only'
                    and background_push.positive(review.get('dataAt'))
                    and 0<=now_ms-review['dataAt']<=60000):
                    item['exitProtectionEvidence']={k:review.get(k) for k in (
                        'status','dataAt','earlyOpposition','trendPhase','meanTrueRangeGold','rangeAt',
                        'modelStopGold','modelStopChanged','candidateGoldStop','brokerVerified','trendProtection')}
                if (session_open and cost.get('status')=='estimated-before-sale-costs'
                    and background_push.positive(cost.get('quoteAt'))
                    and 0<=now_ms-cost['quoteAt']<=90000):
                    item['acquisitionEvidence']={k:cost.get(k) for k in (
                        'status','quoteAt','fxOriginalClockVerified','beforeSaleCostsCHF','spreadCHF','acquisitionTotalCHF',
                        'acquisitionFeesCHF','indicativeBidProceedsCHF','exitFeeBudgetBeforeLossCHF','netProfitCHF',
                        'peakBeforeSaleCostsCHF','givebackBeforeSaleCostsCHF','breakEvenBeforeSaleCostsProduct')}
                quote=stored.get('productProfitEvidence') or {}
                if (session_open and quote.get('status')=='observed-gross-only'
                    and quote.get('tradeId')==item['id'] and quote.get('brokerVerified') is False
                    and background_push.positive(quote.get('dataAt'))
                    and 0<=now_ms-quote['dataAt']<=90000):
                    item['observedProductProtection']={k:quote.get(k) for k in (
                        'bid','ask','dataAt','profitGross','peakGross','givebackGross','source','brokerVerified')}
                    cached=cached_stop_view(item,stored,quote,now_ms)
                    if cached is not None:item['cachedStopReview']=cached
        devices=conn.execute("SELECT trade_enabled,active_trade,background_config FROM subscriptions").fetchall()
        for item in result['trades']:
            item['pushDevices']=sum(1 for enabled,active,cfg in devices if enabled and active and
                ((cfg or {}).get('trade') or {}).get('tradeId')==item['id'])
        if tid:
            from trade_stop_review import read as read_stops
            result['stopReview']=read_stops(conn,tid)
            rows=conn.execute('''SELECT seq,recorded_at,kind,payload FROM bob_real_trade_events
              WHERE trade_id=%s AND (%s::bigint IS NULL OR seq<%s::bigint) ORDER BY seq DESC LIMIT 501''',(tid,before,before)).fetchall()
            result['more']=len(rows)>500;rows=rows[:500]
            result['events']=[dict(seq=s,at=a.isoformat(),kind=k,payload=p) for s,a,k,p in rows]
            for item in result['trades']:
                if item['id']==tid and not item['active']:
                    from trade_learning_review import review
                    item['evaluation']=review(conn,item['snapshot'])
                    result['evaluation']=item['evaluation']
            result['nextBefore']=rows[-1][0] if rows else None
        return result
    raise ValueError('Unbekannte Journalaktion')

def observe(conn,bundle):
    # Runs independently of notification permission, including with the app closed.
    rows=conn.execute('SELECT id,settings,state,snapshot FROM bob_real_trades WHERE active=TRUE FOR UPDATE').fetchall()
    active_ids={row[0] for row in rows}
    pending=[]
    for tid,settings,state,snapshot in rows:
        now=int(time.time()*1000)
        if now-state.get('journalCheckedAt',0)<25000:
            if len(active_ids)>1:
                items=trade_portfolio_alerts.live_alerts(state.get('portfolioOutbox'),tid,now)
                if items:pending.append((tid,items))
            continue
        try:
            # Record estimates independently of the notification and technical-analysis pipelines.
            # Only correctly sourced, fresh spot/FX pairs produce historical points.
            product_trade_history.append(conn,tid,(settings.get('trade') or {}).get('product'),bundle.get('spots'))
            market=background_push.analyze(bundle,settings)
            next_state,events=background_push.advance(state,settings,market,False,True)
            evidence={k:market.get(k) for k in ('baseDirection','learningPolicy','direction','ready','priceFresh','price','dataAt','analysisBarAt','decisionReason','score','context','trendContext','plan','suggestedStop','suggestedTarget','ruleVersion','entryTimingGate','entryQuality','minuteEntry','analysisWarnings')}
            evidence['planAfter']=next_state.get('trade');evidence['recommendations']=events
            if next_state.get('productProfitEvidence') is not None:
                evidence['productProfitEvidence']=next_state['productProfitEvidence']
                try:
                    costs=trade_protection_context.acquisition_view(snapshot,next_state['productProfitEvidence'],market,state.get('acquisitionEvidence'),int(time.time()*1000))
                    next_state['acquisitionEvidence']=trade_protection_context.preserve_acquisition_peak(costs,state.get('acquisitionEvidence'),snapshot)
                except (TypeError,ValueError,AttributeError,ArithmeticError):
                    next_state['acquisitionEvidence']={'status':'acquisition-evidence-unavailable','brokerVerified':False,'netProfitCHF':None}
                # Derived display-only figures already exist in the overwritten
                # current state. Do not duplicate them in every append-only row.
                evidence['acquisitionEvidence']={k:v for k,v in next_state['acquisitionEvidence'].items()
                    if k not in ('acquisitionTotalCHF','acquisitionFeesCHF','indicativeBidProceedsCHF',
                                'indicativeAskValueCHF','bidAskSpreadProduct','spreadAlreadyInBid',
                                'acquisitionFeesAlreadyInTotal','exitFeeBudgetBeforeLossCHF','exitFeesCHF')}
            else:
                next_state.pop('acquisitionEvidence',None)
            evidence['tradeTrendEvidence']=next_state.get('tradeTrendEvidence')
            # Preserve changed protection decisions and new original-frame
            # context, not another copy of the same model state every cycle.
            new_exit=next_state.get('exitProtectionEvidence') or {}
            old_exit=state.get('exitProtectionEvidence') or {}
            if (new_exit.get('modelStopChanged') is True or
                new_exit.get('status')!=old_exit.get('status') or
                new_exit.get('minuteCloseAt')!=old_exit.get('minuteCloseAt')):
                if new_exit:
                    evidence['exitProtectionEvidence']={k:v for k,v in new_exit.items()
                        if k!='series'}
            model=(settings.get('trade') or {}).get('product')
            point=product_trade_history.calculate(model,bundle.get('spots'))
            if point:
                stop=(evidence.get('planAfter') or {}).get('stop')
                product_stop=background_push.product_price({**model,'fxScenario':point['fxRate']},stop)
                evidence['productEvidence']={**point,'stop':product_stop,'provenance':'contemporaneous-model-not-broker'}
                next_state['stopCostGap']=trade_holiday_review.stop_cost_gap(next_state.get('acquisitionEvidence'),product_stop,next_state.get('productProfitEvidence'),int(time.time()*1000),point)
                # Compare cached broker observation, not an order mutation.
                try:
                    import snaptrade_bridge
                    next_state['cachedStopReview']=snaptrade_bridge.cached_stop_comparison(model,product_stop,int(time.time()*1000))
                except Exception:
                    next_state['cachedStopReview']={'status':'cached-stop-review-unavailable','brokerVerified':False,'activeStopVerified':False}
            else:
                next_state.pop('cachedStopReview',None)
                next_state.pop('stopCostGap',None)
            evidence['stopCostGap']=next_state.get('stopCostGap')
            evidence['cachedStopReview']=next_state.get('cachedStopReview')

            evidence['delivery']='Nur protokolliert; tatsächlicher Push-Versand wird separat erfasst'
            if len(active_ids)>1:
                items=trade_portfolio_alerts.remember(state,tid,events,int(time.time()*1000))
                next_state['portfolioOutbox']=items
                next_state['portfolioPendingCount']=len(items)
            else:
                next_state.pop('portfolioOutbox',None)
                next_state.pop('portfolioPendingCount',None)
            event(conn,tid,'observation',evidence,str(now))
            next_state['journalCheckedAt']=now
            conn.execute('UPDATE bob_real_trades SET state=%s::jsonb,updated_at=now() WHERE id=%s',(json.dumps(next_state),tid))
            if len(active_ids)>1 and next_state.get('portfolioOutbox'):
                pending.append((tid,next_state['portfolioOutbox']))
        except Exception as exc:
            event(conn,tid,'observation-error',{'error':type(exc).__name__,'at':now},str(now))
    return active_ids,pending


def sale_matches(snapshot, receipt):
    """Full sale only. Source clock stays local when the receipt has no zone."""
    if receipt.get('status')!='pending-review' or receipt.get('side')!='SELL':return False
    if not isinstance(receipt.get('orderIdDigest'),str) or not re.fullmatch(r'[0-9a-f]{64}',receipt['orderIdDigest']):return False
    product=snapshot.get('product') or {}
    if product.get('currency','EUR')!='EUR':return False  # EUR receipt prices must not close a native CHF position.
    if product.get('isin')!=receipt.get('isin') or product.get('quantity')!=receipt.get('quantity'):return False
    if not background_push.positive(receipt.get('priceEur')):return False
    try:
        if not snapshot['purchase'].get('at'):
            from trade_workflow import receipt_clock
            bought_local=receipt_clock({'executedLocal':snapshot['purchase']['executedLocal']})
            sold_local=receipt_clock(receipt)
            return bought_local<sold_local<=datetime.now(ZoneInfo('Europe/Zurich')).replace(tzinfo=None)
        bought=datetime.fromisoformat(snapshot['purchase']['at'].replace('Z','+00:00'))
        if bought.tzinfo is None:return False
        if receipt.get('executedAt'):
            sold=datetime.fromisoformat(receipt['executedAt'].replace('Z','+00:00'))
            return sold.tzinfo is not None and bought<sold<=datetime.now(timezone.utc)
        # DEGIRO CH receipts print a local wall clock; use it only for ordering,
        # never manufacture an execution UTC timestamp or a quote timestamp.
        sold=datetime.strptime(receipt['executedLocal'],'%d.%m.%Y %H:%M:%S')
        return bought.astimezone(ZoneInfo('Europe/Zurich')).replace(tzinfo=None)<sold<=datetime.now(ZoneInfo('Europe/Zurich')).replace(tzinfo=None)
    except (KeyError,TypeError,ValueError):return False


def matched_email_chf_settlement(snapshot, sale, imported):
    """Only an unambiguous earlier matching BUY + SELL pair yields actual CHF P&L.

    Source is AgentMail evidence, not an independent broker account connection.
    """
    from trade_workflow import receipt_clock
    product=snapshot.get('product') or {}
    if product.get('currency','EUR')!='EUR':
        return None
    if sale.get('status')!='pending-review' or sale.get('side')!='SELL':
        return None
    qty=product.get('quantity')
    if type(qty) not in (int,float) or qty<=0:
        return None
    if (type(sale.get('totalChf')) not in (int,float)
            or type(sale.get('costsChf')) not in (int,float)
            or not math.isfinite(sale['totalChf']) or not math.isfinite(sale['costsChf'])
            or sale['totalChf']<=0 or sale['costsChf']<0):
        return None
    try:
        sold=receipt_clock(sale)
        purchase=snapshot.get('purchase') or {}
        anchored=receipt_clock({'executedAt':purchase.get('at'),'executedLocal':purchase.get('executedLocal')}) if purchase.get('at') or purchase.get('executedLocal') else None
    except (KeyError,TypeError,ValueError):
        return None
    candidates=[]
    for record in imported:
        if not isinstance(record,dict) or record.get('status')!='pending-review' or record.get('side')!='BUY':
            continue
        if record.get('isin')!=product.get('isin') or record.get('quantity')!=qty:
            continue
        if record.get('orderIdDigest')==sale.get('orderIdDigest'):
            continue
        if (type(record.get('priceEur')) not in (float,int) or
                type(product.get('entry')) not in (float,int) or
                abs(record['priceEur']-product['entry'])>0.011):
            continue
        if (type(record.get('totalChf')) not in (float,int)
                or type(record.get('costsChf')) not in (float,int)
                or not math.isfinite(record['totalChf']) or not math.isfinite(record['costsChf'])
                or record['totalChf']<=0 or record['costsChf']<0):
            continue
        try:
            purchased=receipt_clock(record)
        except (KeyError,TypeError,ValueError):
            continue
        if anchored is not None and purchased!=anchored:
            continue
        if not purchased<sold or (sold-purchased).total_seconds()>7*86400:
            continue
        candidates.append((record,purchased))
    # Forwarded and original AgentMail copies can describe the SAME DEGIRO
    # execution. Deduplicate by the verified-in-text order ID digest only when
    # every relevant number/time agrees; conflicting copies must fail closed.
    unique={}
    for record, purchased in candidates:
        key=record.get('orderIdDigest')
        if not isinstance(key,str) or not re.fullmatch(r'[0-9a-f]{64}',key):
            return None
        fingerprint=(record.get('isin'),record.get('quantity'),record.get('priceEur'),
                     record.get('totalChf'),record.get('costsChf'),purchased)
        if key in unique and unique[key][2]!=fingerprint:
            return None
        unique[key]=(record,purchased,fingerprint)
    if len(unique)!=1:
        return None
    buy, purchased, _=next(iter(unique.values()))
    return {'purchaseTotalCHF':buy['totalChf'],
            'saleTotalCHF':sale['totalChf'],
            'purchaseFeesCHF':buy['costsChf'],
            'saleFeesCHF':sale['costsChf'],
            'netCHF':round(sale['totalChf']-buy['totalChf'],2),
            'purchaseExecutedLocal':purchased.strftime('%d.%m.%Y %H:%M:%S'),
            'saleExecutedLocal':sold.strftime('%d.%m.%Y %H:%M:%S'),
            'purchaseOrderIdDigest':buy.get('orderIdDigest'),
            'saleOrderIdDigest':sale.get('orderIdDigest'),
            'source':'Zwei abgeglichene Original-Mailbelege, keine direkte DEGIRO-API',
            'exitReason':'other'}


def terminal_late_sale(snapshot, imported):
    """A terminal lifecycle is not a fill. Match only a complete, unique late mail pair.

    A broker redemption/zero cash settlement needs its own original evidence.
    Never turn the issuer lifecycle flag into a sale price or payment.
    """
    if (snapshot.get('active') is not False or snapshot.get('closureSource')!='issuer-terminal'
            or snapshot.get('exitReceipt') or snapshot.get('settlement') or snapshot.get('actualExecution')):
        return None
    from trade_workflow import receipt_clock
    try:
        purchase=snapshot['purchase']
        bought=receipt_clock({'executedAt':purchase.get('at'),'executedLocal':purchase.get('executedLocal')})
        proof=snapshot['terminalEvidence']
        if proof.get('kind')!='issuer-terminal':return None
        ended=datetime.fromisoformat(proof['observedAt'].replace('Z','+00:00'))
        if ended.tzinfo is None:return None
        end=ended.astimezone(ZoneInfo('Europe/Zurich')).replace(tzinfo=None)
    except (KeyError,TypeError,ValueError,AttributeError):return None
    product=snapshot.get('product') or {}
    if not product.get('isin') or proof.get('isin')!=product['isin'] or proof.get('currency')!=product.get('currency'):
        return None
    sales={}
    for record in imported:
        if not isinstance(record,dict) or record.get('isin')!=product['isin'] or record.get('status')!='pending-review':
            continue
        try: at=receipt_clock(record)
        except (KeyError,TypeError,ValueError,AttributeError):return None
        if at<bought or at>end:continue
        # Another purchase or any partial/ambiguous sale makes automatic matching unsafe.
        if record.get('side')=='BUY':
            if at!=bought:return None
            continue
        if record.get('side')!='SELL' or not sale_matches(snapshot,record):return None
        digest=record['orderIdDigest']
        fingerprint=(at,record.get('quantity'),record.get('priceEur'),record.get('totalChf'),record.get('costsChf'))
        if digest in sales and sales[digest][0]!=fingerprint:return None
        sales[digest]=(fingerprint,record)
    if len(sales)!=1:return None
    sale=next(iter(sales.values()))[1]
    pair=matched_email_chf_settlement(snapshot,sale,imported)
    return (sale,pair) if pair is not None else None


def recover_closed_settlements(conn):
    """Retry late receipts for closed trades without reopening or overwriting fills."""
    rows=conn.execute("""SELECT id,snapshot FROM bob_real_trades WHERE active=FALSE
      AND (snapshot->'exitReceipt' IS NOT NULL OR snapshot->>'closureSource'='issuer-terminal')
      AND (snapshot->'settlement' IS NULL OR snapshot->'settlement'='null'::jsonb)
      AND (snapshot->'actualExecution' IS NULL OR snapshot->'actualExecution'='null'::jsonb)
      ORDER BY updated_at DESC LIMIT 100 FOR UPDATE""").fetchall()
    if not rows:return 0
    receipts=conn.execute('SELECT payload FROM bob_trade_email_import ORDER BY imported_at DESC LIMIT 500').fetchall()
    imported=[p.get('result') or {} for (p,) in receipts]
    count=0
    for tid,snapshot in rows:
        sale=snapshot.get('exitReceipt') or {}
        if not sale and snapshot.get('closureSource')=='issuer-terminal':
            matched=terminal_late_sale(snapshot,imported)
            if matched is None:continue
            sale,pair=matched
            # Do not allocate the same sale to another position or guess between
            # multiple journaled purchases of this ISIN. Existing record-only
            # purchase rows are excluded from the competing active trade check.
            conflict=conn.execute("""SELECT id FROM bob_real_trades WHERE id<>%s AND
              (snapshot->'exitReceipt'->>'orderIdDigest'=%s OR
               (snapshot->'product'->>'isin'=%s AND
                COALESCE(snapshot->>'recordOnly','false')<>'true')) LIMIT 1""",
              (tid,sale['orderIdDigest'],sale['isin'])).fetchone()
            if conflict:continue
            snapshot={**snapshot,'exitReceipt':{**sale,'source':'Später zugeordnete DEGIRO-Mailbelege (keine direkte Brokerabrechnung)'}}
        else:
            if not sale_matches(snapshot,sale):continue
            pair=matched_email_chf_settlement(snapshot,sale,imported)
            if pair is None:continue
        snapshot={**snapshot,'settlement':pair}
        snapshot['evaluation']=trade_risk_review.evaluation(snapshot)
        conn.execute('UPDATE bob_real_trades SET snapshot=%s::jsonb,updated_at=now() WHERE id=%s',
                     (json.dumps(snapshot),tid))
        event(conn,tid,'settlement-recovered',snapshot['evaluation'],'settlement-'+sale['orderIdDigest'])
        count+=1
    return count


def close_issuer_terminal(conn,tid,expected,evidence):
    """Close only the observed, unchanged trade; no settlement or fill inference."""
    row=conn.execute('SELECT active,snapshot,opened_at FROM bob_real_trades WHERE id=%s FOR UPDATE',(tid,)).fetchone()
    if not row or not row[0]:return False
    current=row[1]
    product=current.get('product') or {}
    if (product.get('isin')!=evidence.get('isin') or product.get('currency')!=evidence.get('currency')
        or product!=(expected.get('product') or {})
        or current.get('monitorStartedAt')!=expected.get('monitorStartedAt')
        or evidence.get('kind')!='issuer-terminal'):return False
    try:
        observed=datetime.fromisoformat(evidence['observedAt'])
        opened=datetime.fromisoformat(current['monitorStartedAt'].replace('Z','+00:00')) if current.get('monitorStartedAt') else row[2]
        if observed.tzinfo is None or opened.tzinfo is None or observed<opened:return False
    except (KeyError,TypeError,ValueError,AttributeError):return False
    snapshot={**current,'active':False,'closedAt':datetime.now(timezone.utc).isoformat(),
              'closureSource':'issuer-terminal','monitoringStatus':'closed','terminalEvidence':evidence}
    conn.execute("""UPDATE bob_real_trades SET active=FALSE,snapshot=%s::jsonb,
      settings=jsonb_set(settings,'{trade}','null'::jsonb),
      state=state-'trade'-'continuedCalculation'-'continuedPlan',updated_at=now()
      WHERE id=%s AND active=TRUE""",(json.dumps(snapshot),tid))
    event(conn,tid,'issuer-terminal-monitoring-closed',evidence,'issuer-terminal')
    trade_completion_notice.enqueue(conn,tid)
    sync_devices(conn)
    return True


def reconcile_sales(conn):
    """Authenticated mailbox evidence ends monitoring; never submits an order."""
    rows=conn.execute('SELECT id,snapshot FROM bob_real_trades WHERE active=TRUE FOR UPDATE').fetchall()
    if not rows:return 0
    receipts=conn.execute('SELECT message_id,payload FROM bob_trade_email_import ORDER BY imported_at DESC LIMIT 100').fetchall()
    count=0
    for mid,payload in receipts:
        receipt=payload.get('result') or {}
        candidates=[row for row in rows if (row[1].get('product') or {}).get('isin')==receipt.get('isin')]
        if len(candidates)!=1:continue
        matches=[(tid,snap) for tid,snap in candidates if sale_matches(snap,receipt)]
        if len(matches)!=1:continue
        # One broker sale may not consume two Bob positions, including on retry.
        prior=conn.execute("SELECT id FROM bob_real_trades WHERE snapshot->'exitReceipt'->>'orderIdDigest'=%s LIMIT 1",(receipt['orderIdDigest'],)).fetchone()
        if prior:continue
        tid,snapshot=matches[0]
        snapshot={**snapshot,'active':False,'closedAt':datetime.now(timezone.utc).isoformat(),
          'exitReceipt':{**receipt,'messageId':mid,'source':'Automatisch zugeordnete DEGIRO-Verkaufsbestätigung aus AgentMail'},
          'closureSource':'sale-email','monitoringStatus':'closed'}
        pair=matched_email_chf_settlement(snapshot,receipt,[p.get('result') or {} for _,p in receipts])
        if pair is not None:
            snapshot['settlement']=pair
            snapshot['evaluation']=trade_risk_review.evaluation(snapshot)
        conn.execute('''UPDATE bob_real_trades SET active=FALSE,snapshot=%s::jsonb,
          settings=jsonb_set(settings,'{trade}','null'::jsonb),
          state=state-'trade',updated_at=now() WHERE id=%s''',(json.dumps(snapshot),tid))
        event(conn,tid,'sale-email-monitoring-closed',snapshot['exitReceipt'],receipt['orderIdDigest'])
        review=trade_risk_review.evaluation(snapshot)
        event(conn,tid,'trade-evaluated',review,'email-sale-'+receipt['orderIdDigest'])
        trade_completion_notice.enqueue(conn,tid)
        rows=[row for row in rows if row[0]!=tid];count+=1
    if count:sync_devices(conn)
    return count


def device_plan(settings, active, journals, closed=()):
    """Private single-owner Bob: attach only opted-in idle devices, never replace another trade."""
    settings=dict(settings or {'timeframe':'15m','trailAtr':1.5})
    linked=settings.get('journalTradeId')
    current=(settings.get('trade') or {}).get('tradeId')
    if current in closed:
        settings.pop('journalTradeId',None)
        settings['trade']=None
        return settings,False
    if linked and current==linked and linked not in journals:
        settings.pop('journalTradeId',None)
        settings['trade']=None
        return settings,False
    if linked and current!=linked:
        # A device has selected another trade; leave its plan untouched.
        return None
    if active and current and not linked:
        return None
    if len(journals)!=1 and not linked:
        return None
    tid=linked or next(iter(journals),None)
    if tid not in journals:
        return None
    saved,state=journals[tid]
    plan=dict(saved.get('trade') or {})
    if not plan.get('active') or plan.get('tradeId')!=tid:
        return None
    # Preserve gains in the central monitor when attaching a new device.
    watched=state.get('trade') or {}
    if watched.get('tradeId')==tid and watched.get('dir')==plan.get('dir') and background_push.positive(watched.get('stop')):
        plan['stop']=(max if plan['dir']=='LONG' else min)(plan['stop'],watched['stop'])
        # A device joining after target extension must receive the same
        # target as the central journal, rather than resurrecting the old one.
        if background_push.positive(watched.get('target')):
            current=plan.get('target')
            plan['target']=(max if plan['dir']=='LONG' else min)(current,watched['target']) if background_push.positive(current) else watched['target']
    settings.update(trade=plan,journalTradeId=tid)
    return settings,True


def sync_devices(conn):
    # Same authenticated private application scope as the journal. Opt-outs are never changed.
    journals={tid:(settings,state) for tid,settings,state in conn.execute(
        'SELECT id,settings,state FROM bob_real_trades WHERE active=TRUE').fetchall()}
    closed={tid for tid, in conn.execute("SELECT id FROM bob_real_trades WHERE active=FALSE AND COALESCE((snapshot->>'recordOnly')::boolean,FALSE)=FALSE").fetchall()}
    if closed:
        # An imported DEGIRO SELL or confirmed screenshot must stop the exact
        # trade's PUSH, including on devices that still have stale local state.
        # Keep trade_enabled/general_enabled: those are preferences for future
        # trades and for unrelated market signals, not this active position.
        # Never touch a device now monitoring another trade.
        conn.execute("""UPDATE subscriptions SET
            active_trade=FALSE,
            trade_monitor=NULL,
            background_config=CASE WHEN background_config IS NULL THEN NULL ELSE
                jsonb_set(background_config - 'journalTradeId',
                          '{trade}', 'null'::jsonb, true) END,
            background_state=COALESCE(background_state,'{}'::jsonb)
                             - 'trade' - 'journalConnected',
            updated_at=now()
          WHERE (trade_monitor->>'tradeId'=ANY(%s)
             OR background_config->'trade'->>'tradeId'=ANY(%s)
             OR background_config->>'journalTradeId'=ANY(%s))
            AND (background_config->'trade'->>'tradeId' IS NULL
              OR background_config->'trade'->>'tradeId'=ANY(%s))""",
          (list(closed),list(closed),list(closed),list(closed)))
    rows=conn.execute("""SELECT id,active_trade,background_config,trade_enabled FROM subscriptions
        WHERE trade_enabled=TRUE OR background_config->'trade'->>'tradeId'=ANY(%s)
        FOR UPDATE SKIP LOCKED""", (list(closed),)).fetchall()
    for sid,active,settings,enabled in rows:
        if not enabled and ((settings or {}).get('trade') or {}).get('tradeId') not in closed:continue
        selected=device_plan(settings,active,journals,closed)
        if selected is None:continue
        updated,new_active=selected
        if updated==settings and active==new_active:continue
        conn.execute('''UPDATE subscriptions SET background_config=%s::jsonb,active_trade=%s,
          background_state=CASE WHEN %s THEN background_state ELSE background_state-'trade'-'journalConnected' END,
          trade_monitor=CASE WHEN %s THEN trade_monitor ELSE NULL END,updated_at=now() WHERE id=%s''',
                     (json.dumps(updated),new_active,new_active,new_active,sid))
