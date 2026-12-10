"""Prospective, observed-quote paper cases; never a broker/order connection."""
import copy
import re
import paper_forward_validation
import hashlib
import json
import adaptive_learning as rule_learning
import paper_case_review
import paper_reflection
import paper_entry_review
import paper_stop_study
import paper_ledger_costs
import ranking_learning
import ranking_lifecycle
import math
import subprocess
import evaluator_runtime
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from pathlib import Path
from zoneinfo import ZoneInfo
import background_push
import stop_target_audit
import paper_ko_guard
import quote_updates

VERSION = 'paper-lifecycle-v2'
START = datetime(2026, 10, 8, tzinfo=ZoneInfo('Europe/Zurich')).timestamp()*1000
NOTE = ('Vorwärts-Simulation ohne Orders. Eine Position, rund 50 % Teilgewinn am ersten Ziel; '
        'Rest folgt Bobs Gewinnschutz und Zielverlängerung. Stop wird niemals gelockert. '
        'Goldplan maximal vier Stunden, neue November-Konten maximal fünf Stunden; immer spätestens 21:45 Zürich. '
        'Nur beobachtete Kurse, keine Ausführung oder sichere Treffer zwischen Messungen. '
        'Produktvergleich: Einstieg Brief / Ausstieg Geld; Anbieterquotierung, kein DEGIRO-Ausführungsnachweis. '
        'Gebühren, Finanzierung, Slippage und Nettogewinn unbekannt. '
        'Fiktives Startkapital 100 EUR, über Tage weitergeführt; ganze Stückzahlen, kein Kredit. '
        'Teilgewinn rund 50 %, auf ganze Stücke abgerundet. Ein Stück wird am ersten Ziel ganz verkauft. '
        'Fehlt der Ausstiegskurs, bleibt Kapital unbewertet bis zum nächsten frischen Geldkurs; '
        'dieser spätere simulierte Verkauf wird separat protokolliert. '
        'Bei automatisch ausgewählten Produkten: verifizierter KO-Puffer, beobachteter fiktiver Sicherheitsausstieg; '
        'kein garantierter Stop oder Kurs. Bei bestätigtem Produktende ohne Abrechnungskurs bleibt das Ergebnis offen. '
        'Falldetails dauerhaft gespeichert; Tagesstatistik fortlaufend ohne festes Enddatum.')

def finite(v):
    return isinstance(v,(int,float)) and not isinstance(v,bool) and math.isfinite(v) and v>0

def stamp(value):
    if finite(value): return value
    try:
        at=datetime.fromisoformat(value.replace('Z','+00:00'))
        return at.timestamp()*1000 if at.tzinfo else None
    except (TypeError,ValueError,AttributeError): return None

def chf_paper_quote(q, now, isin):
    """Dated native CHF observations projected into EUR for paper ledgers only."""
    from swissquote_quotes import eligible_primary, current_pair
    if not eligible_primary(q, isin) or (q.get('metadata') or {}).get('tradingHalted'):
        return None
    clock=datetime.fromtimestamp(now/1000, timezone.utc)
    native=current_pair(q, clock)
    if native is None:
        return None
    times=[stamp(native.get(k)) for k in ('bidAt','askAt')]
    quote_at=stamp(native.get('quoteAt'))
    if (not finite(native.get('bid')) or not finite(native.get('ask')) or native['ask']<native['bid']
            or any(t is None or not 0<=now-t<=90000 for t in times)
            or quote_at is None or quote_at != min(times)):
        return None
    from sg_chf import convert_analysis
    converted=convert_analysis(dict(chartEvidence=dict(bid=native['bid'],ask=native['ask'],
        currency='CHF',pointAt=datetime.fromtimestamp(min(times)/1000,timezone.utc).isoformat())), now=clock)
    fx=converted.get('currencyConversion');chart=converted.get('chartEvidence')
    if not fx or not chart or not 0<=now-stamp(fx['at'])<=90000:
        return None
    out=copy.deepcopy(q)
    out.update(isin=isin,found=True,marketOpen=True,paperQuoteAccepted=True,
        paperNativeQuote=copy.deepcopy(native),paperFxConversion=fx,currencyConversion=fx,
        paperIssuerSource=q.get('source'),paperIssuerSourceUrl=q.get('sourceUrl'),
        source=native['source'],venue='Swiss DOTS',currency='EUR',bid=chart['bid'],ask=chart['ask'],
        price=chart['ask'],bidAt=native['bidAt'],askAt=native['askAt'],quoteAt=native['quoteAt'],
        priceKind=native['priceKind'],isExecutableQuote=False,degiroExecutable=False,
        paperQuoteLabel='Simulationskurs · '+native['source']+' · CHF in EUR umgerechnet · keine DEGIRO-Ausführung')
    inputs=(out.get('leverageCalculation') or {}).get('inputs')
    if isinstance(inputs,dict):
        inputs.update(usdEur=fx['evidence']['eur'],quoteCurrency='EUR',askEur=chart['ask'],
                      fxDataAt=fx['evidence']['dataAt'],fxEffectiveAt=fx['evidence']['eurAt'])
    return out


def paper_quote(q, now, isin):
    """Project a validated public LiveTrading pair into the paper ledger only.

    Never change the provider payload, source clocks or broker execution flags.
    Product approval, leverage, KO and strategy checks remain independent.
    """
    if not isinstance(q, dict) or q.get('isin') != isin:
        return q
    converted=chf_paper_quote(q,now,isin)
    if converted is not None:return converted
    if (q.get('found') is True and q.get('isExecutableQuote') is not False
            and all(stamp(q.get(k)) is not None and 0 <= now-stamp(q[k]) <= 90000 for k in ('bidAt','askAt'))):
        return q
    meta = q.get('metadata') or {}
    if (q.get('productVerified') is not True or q.get('sourceDisabled')
            or meta.get('status') != 1 or meta.get('tradingHalted') is True):
        return q
    from comdirect_quotes import matches_primary
    candidates = [q.get('analysisQuote'), q.get('secondaryQuote')]
    valid = []
    for pair in candidates:
        if not isinstance(pair, dict):
            continue
        if (pair.get('isin') != isin or pair.get('currency') != 'EUR'
                or not matches_primary(q, pair)
                or pair.get('priceKind') != 'market-observation'
                or pair.get('delayed') or pair.get('isExecutableQuote') is not False
                or pair.get('degiroExecutable') is not False
                or not finite(pair.get('bid')) or not finite(pair.get('ask'))
                or pair['ask'] < pair['bid']):
            continue
        times = [stamp(pair.get(k)) for k in ('bidAt', 'askAt', 'quoteAt')]
        if not all(t is not None and 0 <= now-t <= 90000 for t in times):
            continue
        if len(set(times)) != 1:
            continue
        valid.append(pair)
    if not valid:
        return q
    pair = max(valid, key=lambda x: stamp(x['quoteAt']))
    out = copy.deepcopy(q)
    out.update(copy.deepcopy(pair))
    out.update(found=True, marketOpen=True, paperQuoteAccepted=True,
               paperIssuerSource=q.get('source'), paperIssuerSourceUrl=q.get('sourceUrl'),
               paperQuoteLabel='Simulationskurs · '+pair['source']+' · keine bestätigte DEGIRO-Ausführung')
    return out

def quote_block_reason(q, now, isin):
    if not isinstance(q,dict):return 'Noch keine Kursantwort vorhanden'
    if q.get('isin')!=isin:return 'ISIN der Kursantwort stimmt nicht überein'
    if not q.get('paperQuoteAccepted'):
        pair=q.get('secondaryQuote') or {}
        at=stamp(pair.get('quoteAt'))
        # Explain a structurally valid but expired backup rather than blaming
        # the newer chart. Validation at its original clock never permits entry.
        if at is not None and at <= now and now-at > 90000:
            historical=paper_quote(q,at,isin)
            if historical.get('paperQuoteAccepted'):
                return 'comdirect-Geld-/Briefkurs älter als 90 Sekunden; neue Quellenquote wird abgerufen'
    if (q.get('priceKind') in ('calculated','issuer-chart') and not q.get('paperFxConversion')) or (q.get('isExecutableQuote') is False and q.get('paperQuoteAccepted') is not True):
        return 'Nur Chart-, Rechen- oder Recherchekurs; kein bestätigter zweiseitiger Handelskurs'
    if q.get('found') is not True:
        code=q.get('quoteFailureCode') or q.get('sourceFailureCode')
        return 'Anbieter liefert keinen bestätigten Handelskurs'+(' ('+str(code)+')' if code else '')
    if q.get('currency')!='EUR':return 'Handelskurs nicht in EUR bestätigt'
    if q.get('marketOpen') is not True:return 'Handelbarkeit beim Kursanbieter nicht bestätigt'
    if not q.get('source'):return 'Kursquelle fehlt'
    if not finite(q.get('bid')) or not finite(q.get('ask')):return 'Geld- oder Briefkurs fehlt'
    if q['ask']<q['bid']:return 'Widersprüchlicher Geld-/Briefkurs'
    times=[stamp(q.get(k) or q.get('quoteAt')) for k in ('bidAt','askAt')]
    if any(at is None for at in times):return 'Quellzeit für Geld-/Briefkurs fehlt'
    if any(at>now for at in times):return 'Kurszeit liegt in der Zukunft'
    if any(now-at>90000 for at in times):return 'Geld-/Briefkurs älter als 90 Sekunden'
    return None


def fresh_quote(q, now, isin):
    q=paper_quote(q,now,isin)
    if quote_block_reason(q,now,isin):return None
    return {k:q.get(k) for k in ('isin','bid','ask','currency','source','quoteAt','bidAt','askAt','paperQuoteLabel','paperNativeQuote','paperFxConversion','isExecutableQuote','degiroExecutable')}

def init(conn):
    conn.execute('''CREATE TABLE IF NOT EXISTS bob_paper_control (
        id INTEGER PRIMARY KEY CHECK(id=1), payload JSONB NOT NULL)''')
    conn.execute('''INSERT INTO bob_paper_control VALUES(1,%s::jsonb) ON CONFLICT DO NOTHING''',
                 (json.dumps(dict(version=VERSION,startAt=START,enabled=True,status='scheduled')),))
    conn.execute('''UPDATE bob_paper_control SET payload=payload || %s::jsonb
        WHERE NOT (payload ? 'initialCapital')''',
        (json.dumps(dict(version=VERSION,initialCapital=100.,cash=100.,equity=100.,dayOpeningEquity=100.,dayProfit=0.,totalProfit=0.,realizedProfit=0.,currency='EUR',capitalPolicy='whole-units-gross-v1')),))
    conn.execute('''CREATE TABLE IF NOT EXISTS bob_paper_products (
        id INTEGER PRIMARY KEY CHECK(id=1), payload JSONB NOT NULL, synced_at TIMESTAMPTZ NOT NULL DEFAULT now())''')
    conn.execute('''CREATE TABLE IF NOT EXISTS bob_paper_cases (
        id TEXT PRIMARY KEY, day TEXT NOT NULL, started_at TIMESTAMPTZ NOT NULL,
        closed_at TIMESTAMPTZ, payload JSONB NOT NULL)''')
    conn.execute('CREATE INDEX IF NOT EXISTS bob_paper_day ON bob_paper_cases(day,started_at)')
    conn.execute('CREATE INDEX IF NOT EXISTS bob_paper_open ON bob_paper_cases(started_at) WHERE closed_at IS NULL')
    conn.execute('''CREATE TABLE IF NOT EXISTS bob_paper_days (
        day TEXT PRIMARY KEY, payload JSONB NOT NULL)''')
    import paper_portfolios
    paper_portfolios.init(conn)
    __import__('model_paper_trial').init(conn)
    paper_stop_study.init(conn)
    __import__('paper_shadow_studies').init(conn)
    __import__('paper_entry_exit_comparison').init(conn)
    __import__('early_warning_spot_study').init(conn)
    __import__('research_restart').init(conn)
    __import__('intraday_timing_study').init(conn)
    __import__('rapid_leverage_study').init(conn)
    __import__('independent_intraday_paper').init(conn)
    __import__('entry_opportunity_study').init(conn)
    __import__('gold_short_scenarios').init(conn)
    __import__('gold_ko_distance_cohorts').init(conn)
    __import__('gold_intraday_ko_leverage').init(conn)

def sync(conn, payload):
    products=payload.get('products')
    if not isinstance(products,list) or not 0<len(products)<=12:raise ValueError('Produktliste ungültig')
    # Empty UI slots are not products. Keep nonempty uncertain OCR rows visible.
    products=[p for p in products if isinstance(p,dict) and
              (str(p.get('isin') or '').strip() or str(p.get('name') or '').strip())]
    if not any(isinstance(p,dict) and p.get('isin') for p in products):
        return dict(ok=True,products=0,preserved=True)
    # The screenshot upload timestamp tracks the active list generation.
    # It must NEVER count as a quote/KO source timestamp.
    uploaded=payload.get('listUploadedAt')
    generation=None
    if uploaded is not None:
        if not isinstance(uploaded,str):
            raise ValueError('Ungültiger Screenshot-Listenstand')
        try:
            generation=datetime.fromisoformat(uploaded.replace('Z','+00:00'))
        except ValueError as exc:
            raise ValueError('Ungültiger Screenshot-Listenstand') from exc
        if generation.tzinfo is None or generation.timestamp()>time.time()+120:
            raise ValueError('Ungültiger zukünftiger Screenshot-Listenstand')
        if payload.get('origin')!='degiro-screenshot':
            raise ValueError('Screenshot-Quellenzuordnung fehlt')
    # Serialize competing tabs/devices. An old tab must not restore an earlier
    # product set after a newer screenshot replaced it.
    old=conn.execute('SELECT payload FROM bob_paper_products WHERE id=1 FOR UPDATE').fetchone()
    previous=old[0] if isinstance(old,(tuple,list)) and old and isinstance(old[0],dict) else {}
    old_time=stamp(previous.get('listUploadedAt'))
    new_time=generation.timestamp()*1000 if generation else None
    if old_time is not None and (new_time is None or new_time<old_time):
        return dict(ok=True,products=len(previous.get('products') or []),
                    preserved=True, reason='Älterer Screenshot-Stand; neuere Produktliste bleibt aktiv')
    if old_time is not None and new_time==old_time and previous.get('listCorrection'):
        return dict(ok=True, products=len(previous.get('products') or []), preserved=True,
                    reason='Geprüfte Listenkorrektur bleibt aktiv; neue Listenbilder können sie ersetzen')
    if old_time is not None and new_time==old_time:
        expected={p.get('isin') for p in previous.get('products') or [] if isinstance(p,dict) and p.get('isin')}
        current={p.get('isin') for p in products if isinstance(p,dict) and p.get('isin')}
        if expected!=current:
            return dict(ok=True,products=len(previous.get('products') or []),
                        preserved=True, reason='Dieselbe Upload-Version enthält widersprüchliche ISINs')
    keys=('isin','name','productDirection','direction','isinConfirmed','price','leverage','ko','spread','spot',
          'quote','snapshot','listVenueEvidence','type','currency','basisPrice','ratio','underlying','contract','maturity')
    def clean(value):
        if isinstance(value,dict):return {str(k):clean(v) for k,v in value.items()
                if not any(s in str(k).lower() for s in ('image','password','token','account','rawtext','ocrtext','dataurl'))}
        if isinstance(value,list):return [clean(v) for v in value[:30]]
        if isinstance(value,str):return value[:2000]
        return value
    safe=dict(products=[{k:clean(p[k]) for k in keys if k in p} for p in products if isinstance(p,dict)],
              references=clean(payload.get('references') or []),fixedBarriers=clean(payload.get('fixedBarriers') or {}),
              listUploadedAt=uploaded if generation else None,
              listOrigin='degiro-screenshot' if generation else 'legacy')
    if not any(p.get('isin') for p in safe['products']):
        return dict(ok=True,products=0,preserved=True)
    text=json.dumps(safe,allow_nan=False)
    if len(text)>180000:raise ValueError('Produktnachweise zu groß')
    # Save original listing proofs before a newer generation replaces snapshots.
    if previous.get('listOrigin') == 'degiro-screenshot' and new_time != old_time:
        import broker_venue_evidence
        broker_venue_evidence.archive_feed(conn, previous)
    conn.execute('''INSERT INTO bob_paper_products(id,payload) VALUES(1,%s::jsonb)
        ON CONFLICT(id) DO UPDATE SET payload=EXCLUDED.payload,synced_at=now()''',(text,))
    if new_time is not None and (old_time is None or new_time > old_time):
        # Previously approved product-Push candidates belong to the old list.
        # Clear just their selection evidence; leave active trade/stop monitors,
        # trade journals and independent market alerts untouched.
        conn.execute('''UPDATE subscriptions SET selection_evidence=NULL, product_selection=NULL
            WHERE selection_evidence IS NOT NULL OR product_selection IS NOT NULL''')
    return dict(ok=True,products=len(safe['products']),listUploadedAt=uploaded)

def paper_entry_window(now):
    """New PAPER positions must fit inside the 21:45 Zurich exit monitor.

    The broader DEGIRO 22:00 listing window is not an exit-capable paper
    session. Market signal/session evidence is checked separately.
    """
    if type(now) not in (int,float) or not math.isfinite(now) or now<=0:
        return False
    local=datetime.fromtimestamp(now/1000,ZoneInfo('Europe/Zurich'))
    return local.weekday()<5 and (8,0)<=(local.hour,local.minute)<(21,45)


def remember_last_trading_entry_block(control, reason, now, entered=False):
    """Keep the last in-window PAPER gate; after-hours state stays separate.

    The regular entry journal may continue recording the 21:45 cutoff, but it
    must not replace the final genuine trading-window diagnosis or its time.
    """
    if not paper_entry_window(now):
        return False
    from paper_profit_summary import entry_block_code
    control['lastTradingEntryBlockCode'] = (
        None if entered else entry_block_code(reason))
    control['lastTradingEntryBlockAt'] = now
    return True


def new_case(market, choice, quote, now, cash=100., cost_model=None,bundle=None,max_holding_minutes=240):
    p=copy.deepcopy(market['plan']);direction=p['direction'];risk=abs(p['entry']-p['stop'])
    local=datetime.fromtimestamp(now/1000,ZoneInfo('Europe/Zurich'))
    if type(max_holding_minutes) is not int or not 1<=max_holding_minutes<=300:
        raise ValueError('Ungültiges Intraday-Zeitlimit')
    if not paper_entry_window(now):
        raise ValueError('PAPER-Einstieg ausserhalb des 08:00-21:45 Monitorfensters')
    end=min(now+max_holding_minutes*60000,local.replace(hour=21,minute=45,second=0,microsecond=0).timestamp()*1000)
    if end<=now:
        raise ValueError('PAPER-Ausstiegsmonitor muss nach Einstieg liegen')
    key=hashlib.sha256(json.dumps([VERSION,market.get('ruleVersion'),market.get('learningPolicy'),market.get('analysisBarAt'),direction,choice['isin']],sort_keys=True).encode()).hexdigest()
    # No currency model is guessed from a leverage number or future contract.
    q=None if choice.get('indicative') or choice.get('estimated') else fresh_quote(quote,now,choice['isin'])
    quantity=(paper_ledger_costs.units(cash,q['ask'],cost_model) if cost_model else math.floor((cash+1e-9)/q['ask'])) if q else None
    if quantity==0:raise ValueError('Kapital reicht nicht für ein Produktstück')
    t=dict(tradeId=key,dir=direction,entry=p['entry'],stop=p['stop'],target=p['target'],initialRisk=risk,instrument='XAU/USD',active=True,product=None)
    return dict(stopStudySetup=paper_stop_study.setup(market,bundle,now),id=key,version=VERSION,status='open',day=local.date().isoformat(),startedAt=now,endsAt=end,
                plan=p,ledgerCostModel=copy.deepcopy(cost_model),product=copy.deepcopy(choice),koGuardRequired=choice.get('koGuardRequired') is True,
                priceBasis=copy.deepcopy(choice.get('priceBasis')),
                entryQuote=q,entryAsk=q['ask'] if q else None,
                entryTiming=dict(version=1,sourceAt=market.get('dataAt'),decisionAt=now,
                    analysisCompletedAt=market.get('analysisCompletedAt')),
                analysis=copy.deepcopy(market),lastAt=market['dataAt'],remaining=1.,goldR=0.,productGrossPct=0. if q else None,
                productReturnKnown=bool(q),netReturnKnown=False,modelOnly=True,partialTaken=False,
                observedPeakValue=quantity*q['ask'] if quantity else None,
                observedMaxDrawdownPct=(1-q['bid']/q['ask'])*100 if quantity else None,
                observedValuationChecks=1 if quantity else 0,
                quantity=quantity,remainingUnits=quantity,pendingUnits=0,cashReleased=0.,bookedUnits=0,
                allocated=quantity*q['ask'] if quantity else None,availableAtEntry=cash,
                entrySpreadEur=round(quantity*(q['ask']-q['bid']),8) if quantity else None,
                entrySpreadPct=round((q['ask']/q['bid']-1)*100,4) if quantity else None,
                capitalMode=('EUR-Ganzstück-Modell nach Beispielkosten' if cost_model else 'EUR-Ganzstück-Bruttomodell') if quantity else 'Goldplan ohne Europosition',
                engine=dict(trade=t),events=[dict(kind='entry',at=market['dataAt'],recordedAt=now,gold=market['price'],quote=q,
                    reason=market.get('decisionReason'),ruleVersion=market.get('ruleVersion'),learningPolicy=market.get('learningPolicy'))])

def advance_case(original, market, quote, now):
    """Stop checks precede trailing; resumed gaps cannot manufacture a win."""
    c=copy.deepcopy(original)
    def event(kind,**extra):
        c['events'].append(dict(kind=kind,at=market.get('dataAt'),recordedAt=now,
            inputEvidence={key:copy.deepcopy(market.get(key)) for key in
                ('dataAt','analysisBarAt','ready','priceFresh','ruleVersion','decisionReason')},**extra))
    def defer_remaining():
        if c.get('remainingUnits'):
            c['pendingUnits']+=c['remainingUnits'];c['remainingUnits']=0;c['remaining']=0.
            c['pendingSince']=now
    terminal_status = paper_ko_guard.terminal(quote, c['product']['isin'])
    if terminal_status and (c['status']=='open' or c.get('pendingUnits')):
        # Provider-confirmed terminal status is not a known executable price
        # or a proven zero recovery. Keep unpriced units pending.
        changed = c.get('koWatchStatus') != terminal_status
        c.update(status='inconclusive',closedAt=c.get('closedAt') or now,
                 productReturnKnown=False,productGrossPct=None,
                 koWatchStatus=terminal_status)
        defer_remaining()
        if changed:event(terminal_status,reason='Emittent meldet Produktende; Abrechnungswert unbekannt, kein erfundener Verkauf')
        return c
    q=fresh_quote(quote,now,c['product']['isin']) if c.get('quantity') else None
    if q and c.get('quantity'):
        value=c.get('cashReleased',0)+(c.get('remainingUnits',0)+c.get('pendingUnits',0))*q['bid']
        peak=max(c.get('observedPeakValue') or c.get('allocated') or value,value)
        if peak>0:
            c['observedPeakValue']=peak
            c['observedMaxDrawdownPct']=max(c.get('observedMaxDrawdownPct') or 0,(1-value/peak)*100)
            c['observedValuationChecks']=c.get('observedValuationChecks',0)+1
    if (c.get('pendingUnits') and q and
            c.get('koWatchStatus') not in ('knockout-confirmed','product-terminated') and
            stamp(q.get('bidAt') or q.get('quoteAt'))>=c['pendingSince']):
        units=c['pendingUnits'];c['cashReleased']+=units*q['bid'];c['bookedUnits']+=units;c['pendingUnits']=0
        import paper_execution_overlay
        event('deferred-sale',units=units,quote=q,
              executionResearch=paper_execution_overlay.assess_paper_exit(
                  isin=c['product']['isin'],reason='deferred-sale',quote=q,now_ms=now,
                  stop_unit=c['plan'].get('unit'),product=c['product']),
              reason='Späterer Modellverkauf zum ersten verfügbaren frischen Geldkurs; kein rückdatierter Ausstieg')
        if not c.get('remainingUnits'):
            c.update(productReturnKnown=True,productGrossPct=(c['cashReleased']/c['allocated']-1)*100,settledAt=now)
    if c['status']!='open':return c
    at=market.get('dataAt');last=c['lastAt']
    if not finite(at) or not 0<=now-at<=60000 or not market.get('priceFresh') or not finite(market.get('price')):
        shared_at=market.get('paperSharedFreshDataAt')
        shared_completed=market.get('paperSharedFreshAnalysisCompletedAt')
        if (market.get('paperSharedFreshAnalysisPending') is True
                and finite(shared_at) and shared_at>last
                and 0<=now-shared_at<=60000
                and finite(shared_completed)
                and shared_at<=shared_completed
                and 0<=now-shared_completed<=90000):
            # Do not import the other process' price or advance any clock.  The
            # replacement instance will evaluate its own authenticated bundle
            # after this transaction releases the advisory lock.
            return c
        if now-last>90000:
            c.update(status='inconclusive',closedAt=now,productReturnKnown=False,productGrossPct=None)
            defer_remaining()
            event('data-gap',reason='Aktuelle Goldkursabdeckung fehlt; kein belegter Ausstieg')
        return c
    if at<=last:return c
    if at-last>90000:
        c.update(status='inconclusive',closedAt=now,productReturnKnown=False,productGrossPct=None)
        defer_remaining()
        event('data-gap',reason='Goldkurslücke über 90 Sekunden; Reihenfolge unbekannt')
        return c
    c['lastAt']=at;p=market['price'];t=c['engine']['trade'];long=t['dir']=='LONG'
    sign=1 if long else -1
    def realize(kind,weight):
        q=fresh_quote(quote,now,c['product']['isin']) if c['entryQuote'] else None
        units=None
        if c.get('quantity'):
            units=min(c['remainingUnits'],round(c['quantity']*weight))
            weight=units/c['quantity'];c['remainingUnits']-=units
            if q:c['cashReleased']+=units*q['bid'];c['bookedUnits']+=units
            else:c['pendingUnits']+=units;c['pendingSince']=now
        c['goldR']+=sign*(p-t['entry'])/t['initialRisk']*weight
        if q and c['productGrossPct'] is not None:c['productGrossPct']+=(q['bid']/c['entryAsk']-1)*100*weight
        else:c.update(productGrossPct=None,productReturnKnown=False)
        c['remaining']=max(0,c['remaining']-weight)
        import paper_execution_overlay
        event(kind,gold=p,weight=weight,units=units,quote=q,stop=t['stop'],target=t['target'],
              executionResearch=paper_execution_overlay.assess_paper_exit(
                  isin=c['product']['isin'],reason=kind,quote=q,now_ms=now,
                  stop_unit=c['plan'].get('unit'),model_stop=t['stop'],product=c['product']))
        if c['remaining']<1e-9:
            c.update(status='closed',closedAt=now,exitReason=kind)
            if c.get('quantity') and not c.get('pendingUnits'):
                c.update(productReturnKnown=True,productGrossPct=(c['cashReleased']/c['allocated']-1)*100)
    if c.get('koGuardRequired'):
        ko_state, ko_error = (paper_ko_guard.assess(c['product'], quote, market, now)
                              if q else (None, 'Kein frischer bestätigter Euro-Produktkurs'))
        if ko_state:
            c['koWatch']=ko_state
            c['koWatchStatus']='confirmed'
            if ko_state['crossed']:
                # An issuer KO is NOT certified by a spot crossing alone.
                # Equally, a bid sampled near that crossing cannot establish
                # that an exit was available before the barrier was struck.
                c.update(status='inconclusive',closedAt=now,
                         productReturnKnown=False,productGrossPct=None,
                         koWatchStatus='crossed-observed')
                defer_remaining()
                event('ko-barrier-crossed-observed',barrierUsd=ko_state['barrierUsd'],
                      reason='Barriere im Goldkurs überschritten; Produktstatus und Abrechnungswert ungeklärt')
                return c
            if ko_state['danger']:
                # Only a pre-barrier risk warning and a fresh bid may create
                # an observed virtual exit. No fill or loss limit guaranteed.
                c['koWatchStatus']='proximity-exit'
                realize('ko-safety-exit',c['remaining'])
                return c
        else:
            c['koWatchStatus']='unverified'
            c['koWatchReason']=ko_error
            # Missing terms never become an invented issuer event or fill.
    stopped=p<=t['stop'] if long else p>=t['stop']
    if stopped:
        realize('stop',c['remaining']);return c
    if now>=c['endsAt']:
        realize('time-exit',c['remaining']);return c
    if c.get('comparisonFixedPlan') is True:
        # Read-only shadow case: original stop/target, same KO/time/gap checks.
        if (p>=t['target'] if long else p<=t['target']):
            realize('target-exit',c['remaining'])
        return c
    if c.get('trendFollow') is True:
        # Separate trend lifecycle: no automatic sale at first profit target;
        # original stop, source-freshness and gap protection above stay intact.
        import trend_follow
        trend_follow.step(c,market,p,t,event,realize)
        return c
    trend=market.get('trendContext') or {}
    trend_intact=market.get('ready') and trend.get('available') is True and trend.get('intact') is True and trend.get('direction')==t['dir']
    if not trend_intact and market.get('ready') and market.get('direction') in ('LONG','SHORT') and market['direction']!=t['dir']:
        realize('reversal-exit',c['remaining']);return c
    target_hit=p>=t['target'] if long else p<=t['target']
    if target_hit and not c['partialTaken']:
        weight=max(1,c['quantity']//2)/c['quantity'] if c.get('quantity') else .5
        realize('partial-profit',weight);c['partialTaken']=True
        if c['status']=='closed':return c
    before=copy.deepcopy(t)
    settings=dict(timeframe='15m',trailAtr=1.5,trade={**t,'stop':c['plan']['stop'],'target':c['plan']['target']})
    engine,alerts=background_push.advance(c['engine'],settings,market,False,True,now=now,log=False)
    c['engine']=engine;t=engine['trade']
    if t['stop']!=before['stop']:event('stop-raised',old=before['stop'],new=t['stop'],gold=p,reason='Bobs Gewinnschutz / technischer Stop')
    if t.get('target')!=before.get('target'):event('target-extended',old=before.get('target'),new=t['target'],gold=p,ruleVersion=market.get('ruleVersion'))
    if target_hit and not trend_intact and t.get('target')==before.get('target'):
        realize('target-exit',c['remaining'])
    elif market.get('ready') and any(e['data']['eventKind']=='profit-weak' for e in alerts):
        realize('profit-taking',c['remaining'])
    return c

def capital_snapshot(control,case,quote,now):
    """Equity and drawdown use observed, fresh EUR bids; gaps stay unknown."""
    units=((case.get('remainingUnits') or 0)+(case.get('pendingUnits') or 0)) if case else 0
    q=fresh_quote(quote,now,case['product']['isin']) if units else None
    equity=(control['cash']+units*q['bid']) if q else (None if units else control['cash'])
    control.update(equity=equity,openUnits=units,capitalAt=now,
                   valuationKnown=equity is not None)
    if units:
        counter='quoteConfirmedChecks' if q else 'quoteMissingChecks'
        control[counter]=control.get(counter,0)+1
        control['quoteStatus']='confirmed' if q else 'missing-or-stale'
        if q:
            control['lastConfirmedQuoteAt']=q.get('bidAt') or q.get('quoteAt')
            control['lastConfirmedQuoteSource']=q.get('source')
    else:
        control['quoteStatus']='no-open-units'
    if equity is not None:
        peak=control.get('peakEquity')
        if not finite(peak):peak=control.get('initialCapital')
        if not finite(peak):peak=equity
        peak=max(peak,equity)
        control['peakEquity']=peak
        dd=max(0.,(peak-equity)/peak*100) if peak>0 else 0.
        control['currentDrawdownPct']=dd
        control['maxDrawdownPct']=max(control.get('maxDrawdownPct') or 0.,dd)
    else:
        control['currentDrawdownPct']=None
    control['dayProfit']=(equity-control['dayOpeningEquity']
                          if equity is not None and control.get('dayOpeningEquity') is not None
                          else None)
    control['totalProfit']=equity-control['initialCapital'] if equity is not None else None
    control['costPeriodProfit']=(equity-control['costsOpeningEquity'] if equity is not None and control.get('costsOpeningEquity') is not None else None)

def entry_block_context(market, choice, control):
    """Copy only decision-time fields needed for later paper-entry review."""
    market = market if isinstance(market, dict) else {}
    choice = choice if isinstance(choice, dict) else {}
    control = control if isinstance(control, dict) else {}
    plan = market.get('plan')
    safe_plan = ({key:copy.deepcopy(plan.get(key))
                  for key in ('kind', 'entry', 'stop', 'target', 'unit')
                  if plan.get(key) is not None}
                 if isinstance(plan, dict) else None)
    return {
        'direction':market.get('direction', 'NEUTRAL'),
        'isin':choice.get('isin'),
        'goldAt':market.get('dataAt'),
        'signalBarAt':market.get('analysisBarAt'),
        'ruleVersion':market.get('ruleVersion'),
        'signalSource':control.get('signalSource'),
        'plan':safe_plan,
    }


# Storage stays bounded to a single Swiss trading day, with at most 96 quarter-hour
# slots and fixed reason codes. This is diagnostic evidence, never entry approval.
PAPER_ENTRY_BUCKET_MS = 15 * 60000
PAPER_ENTRY_MAX_BUCKETS = 96
PAPER_ENTRY_WINDOW_PROFILES = frozenset(('trend800nov', 'normal1000nov', 'ema3000nov', 'noema5000nov'))


def paper_entry_reason_code(reason):
    """Fixed, non-identifying forward-only classification of paper blockers.

    Detailed reason text remains in its separately bounded original journal.
    This counter summarises observed checks, not rejected executable orders.
    New classifications apply only to future aggregation; no stored window is
    rewritten and no live/paper entry or risk gate is changed.
    """
    text = str(reason or '')
    ema_stretch = any(f'Preis über {threshold} ATR von EMA20' in text
                      for threshold in ('1,5', '2,5'))
    signal_age = any(f'älter als {minutes} Minuten' in text
                     for minutes in (15, 30))
    if ema_stretch and signal_age:
        return 'ema-stretch-and-signal-age'
    if ema_stretch:
        return 'ema-stretch'
    if signal_age:
        return 'signal-age'
    if text.startswith('Goldkurs nicht aktuell'):
        return 'gold-stale'
    if '5m-Daten veraltet' in text or any(part.strip().lower().startswith('5m: veraltet')
            for part in text.split(';')) or text.lower().startswith('marktanalyse wartet: 5m: veraltet'):
        return 'five-minute-bar-stale'
    if any(part in text.lower() for part in ('technikhistorie: veraltet', '15m: veraltet')):
        return 'candle-history-stale'
    # This exact generic text is emitted when market.direction is NEUTRAL.
    # Real invalid directional stop/target plans retain plan-or-timing.
    if text == 'ABWARTEN: kein bestätigter gültiger Goldplan':
        return 'no-direction'
    if text.startswith('Zwei-5m-Test:'):
        return 'two-candle-wait'
    # Prospectively separate the three dominant November-campaign blockers
    # instead of hiding their frequency under "plan-or-timing". Exact ATR
    # comparisons are still made by the existing isolated campaign gates.
    if ('Aktueller Spot und letzter Kerzenschluss weichen über' in text
            and 'ATR ab' in text):
        return 'spot-close-distance'
    if 'Trendstärke schwach' in text and 'zweite Schlusskerze' in text:
        return 'weak-trend-confirmation'
    if 'Mindest-CRV bis zur Hürde nicht erfüllt' in text:
        return 'crv-obstacle'
    if 'Stopp-/Zielplan' in text or text.startswith('Einstieg wartet:'):
        return 'plan-or-timing'
    if text.startswith('KO-Schutz:'):
        return 'ko-safety'
    if 'Produkt' in text or 'Kurs' in text:
        return 'product-or-quote'
    if 'Risikobudget' in text or 'Tagesverlustgrenze' in text:
        return 'capital-risk'
    if text.startswith('Einstiegscheckliste:'):
        return 'entry-checklist'
    if text.startswith('Diese Signal-Kerze wurde bereits'):
        return 'duplicate-bar'
    return 'other'

def paper_entry_time_bucket(day_data, now, wait, entry):
    """Record ONLY future observation-time aggregate; never fabricate backfills.

    Swiss 15-minute wall-clock boundaries coincide with UTC epoch 15-minute
    boundaries, including around daylight-saving transitions. The source clock
    is retained separately and never turned into an approved execution time.
    """
    if type(now) not in (int, float) or not math.isfinite(now) or now <= 0:
        return
    buckets = day_data.setdefault('entryTimeBuckets15mV1', {})
    if not isinstance(buckets, dict):
        return
    slot = str(int(now // PAPER_ENTRY_BUCKET_MS) * PAPER_ENTRY_BUCKET_MS)
    if slot not in buckets and len(buckets) >= PAPER_ENTRY_MAX_BUCKETS:
        day_data['entryTimeBucketsTruncated'] = True
        return
    item = buckets.setdefault(slot, dict(firstAt=now, lastAt=now, checks=0,
                                         reasonCodes={}, directions={}))
    item['checks'] += 1
    item['lastAt'] = now
    code = paper_entry_reason_code(wait)
    item['reasonCodes'][code] = item['reasonCodes'].get(code, 0) + 1
    direction = entry.get('direction') if isinstance(entry, dict) else None
    direction = direction if direction in ('LONG', 'SHORT', 'NEUTRAL') else 'unknown'
    item['directions'][direction] = item['directions'].get(direction, 0) + 1
    gold_at = entry.get('goldAt') if isinstance(entry, dict) else None
    if type(gold_at) in (int, float) and math.isfinite(gold_at) and gold_at > 0:
        item.setdefault('firstGoldAt', gold_at)
        item['lastGoldAt'] = gold_at
    signal_at = entry.get('signalBarAt') if isinstance(entry, dict) else None
    if type(signal_at) in (int, float) and math.isfinite(signal_at) and signal_at > 0:
        item.setdefault('firstSignalBarAt', signal_at)
        item['lastSignalBarAt'] = signal_at
    day_data.setdefault('entryTimeBucketsFirstObservedAt', now)


def day_update(conn, day, closed=None, wait=None, now=None,capital=None,product=None,entry=None,checklist=None):
    row=conn.execute('SELECT payload FROM bob_paper_days WHERE day=%s',(day,)).fetchone()
    d=row[0] if row else dict(cases=0,closed=0,inconclusive=0,goldPositive=0,goldNegative=0,goldFlat=0,
                             productKnown=0,productPositive=0,productNegative=0,waitChecks=0)
    d.update(lastCheckedAt=now)
    if checklist:
        d['lastEntryChecklist']=copy.deepcopy(checklist)
        counters=d.setdefault('entryCheckCounts',{})
        for item in checklist['checks']:
            key=item['label']+' · '+item['state']
            counters[key]=counters.get(key,0)+1
    if capital:
        d.update(openingCapital=capital.get('dayOpeningEquity'),capital=capital.get('equity'),cash=capital['cash'],
                 dayProfit=capital.get('dayProfit'),totalProfit=capital.get('totalProfit'),openUnits=capital.get('openUnits',0),
                 capitalAt=now,valuationKnown=capital.get('valuationKnown',True),initialCapital=capital['initialCapital'],
                  observedMaxDrawdownPct=capital.get('maxDrawdownPct'),
                  quoteMissingChecksSinceStart=capital.get('quoteMissingChecks',0),
                  quoteConfirmedChecksSinceStart=capital.get('quoteConfirmedChecks',0))
        d.update(costsDebitedEur=capital.get('costsDebitedEur'),costPeriodProfit=capital.get('costPeriodProfit'),costsStartedAt=capital.get('costsStartedAt'))
        d.update(realizedProfit=capital.get('realizedProfit',0),dayRealizedProfit=capital.get('realizedProfit',0)-capital.get('dayOpeningRealized',0))
    if wait:
        d.update(waitChecks=d['waitChecks']+1,lastWait=wait)
        if entry:
            counts=d.setdefault('entryBlockCounts',{})
            counts[wait]=counts.get(wait,0)+1
            if (isinstance(capital, dict)
                    and capital.get('portfolio') in PAPER_ENTRY_WINDOW_PROFILES):
                paper_entry_time_bucket(d, now, wait, entry)
            records=d.setdefault('entryBlocks',[])
            observed=dict(at=now,reason=wait,**entry)
            if records and all(records[-1].get(k)==observed.get(k) for k in ('reason','direction','isin')):
                records[-1].update(lastAt=now,checks=records[-1].get('checks',1)+1)
            else:records.append({**observed,'lastAt':now,'checks':1})
            if len(records)>200:
                d['entryBlocksTruncated']=True
                del records[:-200]
    if closed:
        d['cases']+=1
        if closed['status']=='closed':
            d['closed']+=1
            value=closed['goldR'];d['goldPositive' if value>0 else 'goldNegative' if value<0 else 'goldFlat']+=1
        else:d['inconclusive']+=1
    product=product or closed
    if product:
        product['performanceAccountingVersion'] = 2
    if product and product.get('status') == 'closed' and product['productReturnKnown']:
        d['productKnown']+=1;d['productPositive' if product['productGrossPct']>0 else 'productNegative']+=1
    conn.execute('''INSERT INTO bob_paper_days VALUES(%s,%s::jsonb)
        ON CONFLICT(day) DO UPDATE SET payload=EXCLUDED.payload''',(day,json.dumps(d)))

def report(conn, day=None):
    control=conn.execute('SELECT payload FROM bob_paper_control WHERE id=1').fetchone()[0]
    feed=conn.execute('SELECT payload,synced_at FROM bob_paper_products WHERE id=1').fetchone()
    day=day or datetime.now(ZoneInfo('Europe/Zurich')).date().isoformat()
    datetime.strptime(day,'%Y-%m-%d')
    cases=conn.execute('SELECT payload FROM bob_paper_cases WHERE day=%s ORDER BY started_at DESC LIMIT 100',(day,)).fetchall()
    stats=conn.execute('SELECT payload FROM bob_paper_days WHERE day=%s',(day,)).fetchone()
    totals=conn.execute('SELECT day,payload FROM bob_paper_days ORDER BY day DESC LIMIT 366').fetchall()
    exclusions = paper_case_review.legacy_exclusions(conn)
    profile = getattr(conn, 'profile', None)
    phase = background_push.degiro_session()
    closed = phase == 'weekend'
    status = dict(control)
    if phase != 'trading' and status.get('status') not in ('completed','ending-pending-quotes') and status.get('enabled') and time.time()*1000 >= status.get('startAt', START):
        status.update(status='market-closed' if closed else 'night-paused' if phase=='night' else 'preparing',
                      reason='Goldmarkt geschlossen · Simulation pausiert' if closed
                             else 'DEGIRO-Nachtmodus · Simulation pausiert, gespeichert und geschützt' if phase=='night'
                             else 'Vorbereitung ab 07:30 Uhr · Simulation startet ab 08:00 Uhr')
    return dict(ok=True,version=VERSION,note=NOTE,control=status,marketClosed=closed,sessionMode=phase,day=day,stats=paper_case_review.adjust_daily(stats[0] if stats else {}, exclusions.get(day)),
                products=[dict(isin=p.get('isin'),direction=p.get('productDirection'),name=p.get('name')) for p in feed[0]['products'] if p.get('isin')] if feed else [],
                productSyncedAt=feed[1].isoformat() if feed else None,cases=[paper_case_review.project_case(r[0], profile) for r in cases],
                evidenceReview=__import__('paper_costs').evidence_report([paper_case_review.project_case(r[0],profile) for r in cases]),
                costReview=__import__('paper_costs').report([r[0] for r in cases]),
                decisionReview=paper_entry_review.daily([r[0] for r in cases],stats[0] if stats else {},day),
                daily=[dict(day=d,**paper_case_review.adjust_daily(s, exclusions.get(d))) for d,s in totals],detailsLimit=100,detailRetentionDays=None,detailRetention='permanent',
                demonstrations=technical_scenarios(), demonstration=technical_demo(control.get('lastGold'),next((p for p in feed[0]['products'] if p.get('productDirection')=='LONG'),None) if feed else None))

def technical_scenarios():
    """Isolated deterministic checks; never persist cases or dispatch alerts."""
    results=[]
    for name, direction, mode in [('LONG: Stop und Ziel','LONG','path'),('SHORT: Stop und Ziel','SHORT','path'),('Rücksetzer: Position halten','LONG','hold'),('Gegenrichtung: Ausstieg','LONG','reverse'),('Momentum schwächer: Gewinnmitnahme','LONG','weak'),('Datenlücke: keine Ergebnisfreigabe','LONG','gap')]:
        now=datetime(2026,10,8,9,tzinfo=ZoneInfo('Europe/Zurich')).timestamp()*1000
        sign=1 if direction=='LONG' else -1
        m=dict(plan=dict(kind='candidate',direction=direction,entry=4100.,stop=4100.-sign*10,target=4100.+sign*20,unit='USD/oz'),price=4100.,priceFresh=True,ready=True,dataAt=now,analysisBarAt=now,ruleVersion='artificial-active-trade-v1',direction=direction,mtf=direction,score=80 if sign==1 else 20,macd=2*sign,signal=sign,atr=10.,decisionReason=name)
        c=new_case(m,dict(isin='TEST',indicative=True,approval='Künstlicher Goldplan ohne Produktkauf'),None,now)
        steps=[.5,1.,2.,2.5,.9] if mode=='path' else [.5,.2] if mode=='hold' else [.5] if mode=='reverse' else [1.2] if mode=='weak' else [0.]
        stops=[c['engine']['trade']['stop']]
        for i,r in enumerate(steps,1):
            at=now+(120000 if mode=='gap' else i*30000)
            p=4100.+sign*r*10
            tick={**m,'price':p,'dataAt':at,'analysisBarAt':now+i*300000,'suggestedTarget':p+sign*20}
            if mode=='hold':tick.update(direction='NEUTRAL',mtf='NEUTRAL',trendContext=dict(available=True,intact=True,direction=direction,phase='PULLBACK'))
            if mode=='reverse':tick.update(direction='SHORT',trendContext=dict(available=True,intact=False,direction='SHORT'))
            if mode=='weak':tick.update(direction='NEUTRAL',mtf='NEUTRAL',score=50,trendContext=dict(available=True,intact=False,phase='WEAKENING'))
            c=advance_case(c,tick,None,at)
            stops.append(c['engine']['trade']['stop'])
        kinds=[e['kind'] for e in c['events']]
        monotonic=all(sign*(b-a)>=0 for a,b in zip(stops,stops[1:]))
        expected={'path':'stop','reverse':'reversal-exit','weak':'profit-taking','gap':'data-gap'}.get(mode)
        passed=monotonic and (c['status']=='open' if mode=='hold' else expected in kinds)
        if mode=='path':passed=passed and all(k in kinds for k in ('partial-profit','target-extended','stop-raised')) and c['remaining']==0
        if mode=='gap':passed=passed and c['status']=='inconclusive'
        c.update(demonstration=True,scenarioName=name,checkPassed=passed,note='Künstlicher Funktionstest. Keine Orders, keine Push-Zustellung, keine Euro-Produktstop-Prüfung; nicht in der Handelsstatistik.')
        results.append(c)
    return results


def technical_demo(reference=None, product=None):
    """Artificial future path, never inserted into observed-case statistics."""
    base=reference if finite(reference) else 4100.
    now=datetime(2026,10,8,9,tzinfo=ZoneInfo('Europe/Zurich')).timestamp()*1000
    risk=base*.002
    market=dict(plan=dict(kind='candidate',direction='LONG',entry=base,stop=base-risk,target=base+2*risk,unit='USD/oz'),
        price=base,priceFresh=True,ready=True,dataAt=now,analysisBarAt=now,ruleVersion='artificial-mechanics-demo',
        direction='LONG',mtf='LONG',score=80,macd=2,signal=1,atr=risk,decisionReason='Künstlicher LONG-Probelauf; kein reales Bob-Signal')
    choice=dict(isin=product['isin'] if product else 'kein Produkt synchronisiert',name=product.get('name') if product else None,
                indicative=True,approval='Mechaniktest, kein Produktkurs und keine Freigabe')
    c=new_case(market,choice,None,now)
    for i,multiple in enumerate((.5,1.,2.,2.5,.9),1):
        at=now+i*30000;p=base+multiple*risk
        tick={**market,'price':p,'dataAt':at,'analysisBarAt':now+i*300000,
              'suggestedStop':p-risk*1.5,'suggestedTarget':p+risk*2}
        c=advance_case(c,tick,None,at)
    c.update(demonstration=True,referenceIsObserved=finite(reference),referenceGold=base,
             note='Künstliche Folgekursfolge zur Funktionsprüfung. Kein historischer Marktfall, keine Renditewertung, keine echte Produktauswahl.')
    return c

def campaign_source_preview(control, bundle, market, now):
    """Observe an independently labeled, short-lived model preview only.

    Never write a price into the real or paper entry, quote, stop, P/L or
    risk path. Returns only a stored presentation annotation.
    """
    # Research-only fallback observation. Never inject an inferred price
    # into market, quotes, entry, balance, stop or historical P/L.
    import simulation_estimates
    spot = (bundle or {}).get('spots') or {}
    source_at = stamp(spot.get('spot_price_as_of'))
    source_price = spot.get('xaus')
    original = (spot.get('is_genuine_xauusd_spot') is True
        and spot.get('xaus_is_spot') is True
        and finite(source_price) and source_price > 0
        and finite(source_at) and 0 <= now-source_at <= 60000
        and market.get('ready') is True and market.get('priceFresh') is True
        and finite(market.get('price')) and abs(market['price']-source_price) <= .001
        and finite(market.get('dataAt')) and abs(market['dataAt']-source_at) <= 2000)
    previous = control.get('campaignLastOriginalSpot') or {}
    if original:
        previous = {'sourceAt': source_at, 'price': source_price}
        control['campaignLastOriginalSpot'] = previous
    if not original and (finite(previous.get('sourceAt'))
            and finite(previous.get('price')) and previous['price'] > 0
            and 0 < now-previous['sourceAt'] <= simulation_estimates.MAX_PRICE_AGE
            and simulation_estimates.same_session(previous['sourceAt'], now)):
        control['campaignEstimatePreview'] = {
            'mode': 'estimated-preview-not-observed',
            'method': 'last-original-price-carry',
            'originalSourceAt': previous['sourceAt'],
            'calculatedAt': now, 'assumedGold': previous['price'],
            'newEntryAllowed': False, 'quoteApproved': False,
            'profitVerified': False, 'simulationOnly': True}
    else:
        control['campaignEstimatePreview'] = None

    return control.get('campaignEstimatePreview')


def paper_entry_candidates(selection, blocked=()):
    """Extend a paper-only shortlist with already vetted research candidates.

    The public/handset Top 3 remain unchanged. Extra candidates come only from
    the selector's existing bounded, non-indicative shortlist and must pass
    every existing quote, KO, strategy, budget and risk check downstream.
    Missing candidates or malformed evidence never become trade approval.
    """
    if not isinstance(selection, dict):
        return []
    blocked = set(blocked or ())
    result, seen = [], set()
    for key in ('choices', 'researchCandidates'):
        rows = selection.get(key)
        if not isinstance(rows, list):
            continue
        # The selector limits researchCandidates to twelve original candidates.
        # Do not permit an unbounded or injected extra list into the ledger.
        for candidate in rows[:12]:
            if not isinstance(candidate, dict):
                continue
            isin = candidate.get('isin')
            if not isinstance(isin, str) or not isin or isin in blocked or isin in seen:
                continue
            if key == 'researchCandidates' and (
                    candidate.get('koGuardRequired') is not True
                    or candidate.get('indicative') or candidate.get('estimated')):
                continue
            result.append(candidate)
            seen.add(isin)
    return result


def ranked_entry_candidate(candidates, quotes, market, now, budget, cost_model=None,
                           require_ko=False):
    """Pick the first *usable* ranked paper candidate, not just the first KO-safe one.

    This is an in-memory selection of already supplied quotes: no network calls,
    new permissions, inferred prices or brokerage orders. Keep the original
    ranking among usable candidates. If none qualifies, return the first
    direction-compatible candidate solely for the existing detailed blocker.
    """
    direction = market.get('direction')
    compatible = []
    for choice in candidates:
        if not isinstance(choice, dict) or not isinstance(choice.get('isin'), str) or not choice['isin']:
            continue
        declared = {choice.get(k) for k in ('direction', 'productDirection')
                    if choice.get(k) in ('LONG', 'SHORT')}
        if len(declared) > 1 or (declared and direction not in declared):
            continue
        compatible.append(choice)
    if type(budget) not in (int, float) or not math.isfinite(budget) or budget <= 0:
        return compatible[0] if compatible else None
    for choice in compatible:
        if (choice.get('indicative') or choice.get('estimated')
                or (require_ko and choice.get('koGuardRequired') is not True)):
            continue
        q = fresh_quote(quotes.get(choice['isin']), now, choice['isin'])
        if not q:
            continue
        if choice.get('koGuardRequired'):
            try:
                ko_reason, _ = paper_ko_guard.entry_reason(
                    choice, quotes.get(choice['isin']), market, now)
            except Exception:
                continue  # An unverifiable guard is never permission to enter.
            if ko_reason is not None:
                continue
        required = (q['ask'] * (1 + cost_model['slippageBpsPerSide'] / 10000)
                    + 3 * cost_model['feeEurPerOrder']) if cost_model else q['ask']
        if required <= budget:
            return choice
    return compatible[0] if compatible else None


def run_once(conn,bundle,market,selection,quotes,now,profile_policy=None):
    row=conn.execute('SELECT payload FROM bob_paper_control WHERE id=1 FOR UPDATE').fetchone()
    control=row[0]
    import paper_research_transition as research_transition
    if (research_transition.completed_candidate(control,profile_policy,now)
            and research_transition.no_unsettled_case(conn)):
        # The control is already locked. Preserve the original final values and
        # clocks without rewriting a completed ledger on every market tick.
        return 'terminal-preserved'
    control.setdefault('initialCapital',100.);control.setdefault('cash',100.);control.setdefault('equity',100.);control.setdefault('realizedProfit',0.)
    local=datetime.fromtimestamp(now/1000,ZoneInfo('Europe/Zurich'));day=local.date().isoformat()
    if control.get('ledgerDay')!=day:
        control.update(ledgerDay=day,dayOpeningEquity=control.get('equity'),dayOpeningRealized=control['realizedProfit'])
    control.update(checkedAt=now,ruleVersion=market.get('ruleVersion'),lastDirection=market.get('direction','NEUTRAL'),lastGold=market.get('price'),goldAt=market.get('dataAt'))
    if profile_policy and profile_policy.get('paper_campaign_entry'):
        campaign_source_preview(control, bundle, market, now)
    phase = background_push.degiro_session(now)
    campaign_end=control.get('retiredAt') or (profile_policy or {}).get('campaign_end')
    if finite(campaign_end) and control.get('endAt') != campaign_end:
        previous_end=control.get('endAt')
        if finite(previous_end) and campaign_end > previous_end:
            # Record the observed balance at extension; never reseed cash or replay
            # the interval after the old deadline. Existing cases remain untouched.
            extensions=list(control.get('campaignExtensions') or [])
            extensions.append(dict(previousEndAt=previous_end,endAt=campaign_end,appliedAt=now,
                previousStatus=control.get('status'),cash=control.get('cash'),
                equity=control.get('equity'),totalProfit=control.get('totalProfit')))
            control['campaignExtensions']=extensions
        control['endAt']=campaign_end
    campaign_over=finite(campaign_end) and now>=campaign_end
    if now >= control['startAt'] and control.get('enabled') and phase != 'trading' and not campaign_over:
        control.update(status='market-closed' if phase=='weekend' else 'night-paused' if phase=='night' else 'preparing',
                       reason='Goldmarkt geschlossen · fiktive Simulation pausiert' if phase=='weekend' else
                              'DEGIRO-Produkte nachts nicht handelbar · Simulation pausiert, Kapitalstand erhalten')
        conn.execute('UPDATE bob_paper_control SET payload=%s::jsonb WHERE id=1',(json.dumps(control),))
        return
    if now<control['startAt']:
        if profile_policy and profile_policy.get('fresh_validation'):
            control.update(status='scheduled', reason='Frischer Vergleich beginnt erst nach echter Live-Initialisierung; keine rückdatierten Einstiege')
        elif profile_policy and profile_policy.get('relaunch'):
            control.update(status='scheduled', reason='Neuer Vergleich ab 09.11.2026 08:00 Zürich; kein Vorab-Einstieg')
        else:
            control.update(status='scheduled',reason='Start am 8.10.2026, danach fortlaufend')
    elif not control.get('enabled'):
        control.update(status='paused',reason='Simulation pausiert')
    else:
        if not campaign_over and phase=='trading':
            paper_forward_validation.start(control,market,now)
        active=conn.execute('SELECT id,payload FROM bob_paper_cases WHERE closed_at IS NULL ORDER BY started_at LIMIT 1 FOR UPDATE').fetchone()
        if campaign_over and not active:
            control.update(status='completed',reason='Alte Testphase abgeschlossen' if control.get('retiredAt') else
                'Neuer 20-Handelstage-Vergleich beendet · unbekannte Fälle getrennt prüfen'
                if profile_policy and profile_policy.get('relaunch') else 'Vergleich beendet · Freitag 16:00 Zürich',
                endAt=campaign_end)
            conn.execute('UPDATE bob_paper_control SET payload=%s::jsonb WHERE id=1',(json.dumps(control),))
            return
        if active:
            key,c=active;released=c.get('cashReleased',0);booked=c.get('bookedUnits',0);q=quotes.get(c['product']['isin'])
            if profile_policy and profile_policy.get('bob_stop_reentry') and c.get('trendFollow'):
                c=copy.deepcopy(c)
                c.update(trendFollow=False,exitPolicy='bob-stop-reentry-v1')
                c['events'].append(dict(kind='stop-policy-changed',at=market.get('dataAt'),recordedAt=now,
                  stop=c['engine']['trade']['stop'],reason='800-EUR-Test übernimmt Bobs gemeinsame Stoppverwaltung; vorhandener Schutzstopp bleibt erhalten'))
            if finite(campaign_end):
                c=copy.deepcopy(c)
                c['endsAt']=min(c['endsAt'],campaign_end)
            c=advance_case(c,market,q,now)
            if c.get('exitReason')=='ko-safety-exit' or c.get('koWatchStatus') in ('knockout-confirmed','product-terminated','crossed-observed'):
                excluded=control.get('koExcluded') or {}
                if excluded.get('day')!=day:excluded={'day':day,'isins':[]}
                if c['product']['isin'] not in excluded['isins']:
                    excluded['isins'].append(c['product']['isin'])
                control['koExcluded']=excluded
            control['cash']+=c.get('cashReleased',0)-released
            control['realizedProfit']+=c.get('cashReleased',0)-released-(c.get('bookedUnits',0)-booked)*(c.get('entryAsk') or 0)
            paper_ledger_costs.apply(control,c)
            capital_snapshot(control,c,q,now)
            if c['status']!='open' and not c.get('counted'):
                day_update(conn,c['day'],closed=c,now=now);c['counted']=True;c['productCounted']=c['productReturnKnown']
            elif c['status']!='open' and c['productReturnKnown'] and not c.get('productCounted'):
                day_update(conn,c['day'],product=c,now=now);c['productCounted']=True
            finished=c['status']!='open' and not c.get('pendingUnits')
            if finished:
                paper_reflection.record(control,c,now)
            if finished and c.get('exitReason')=='stop':
                control.update(lastStopAt=c.get('closedAt'),lastStopBar=market.get('analysisBarAt'))
            conn.execute('UPDATE bob_paper_cases SET payload=%s::jsonb,closed_at=to_timestamp(%s) WHERE id=%s',
                         (json.dumps(c),(c.get('settledAt') or c.get('closedAt'))/1000 if finished else None,key))
            control.update(status='running',reason='Simulationsfall '+c['status']+(' · Euroverkauf wartet auf Kurs' if c.get('pendingUnits') else ''),activeCase=None if finished else key)
            if campaign_over:
                control.update(status='completed' if finished else 'ending-pending-quotes',
                    reason='Vergleich beendet' if finished else 'Vergleich beendet · unbelegte Ausstiegsbewertung bleibt offen',endAt=campaign_end)
            day_update(conn,day,now=now,capital=control)
        elif __import__('paper_research_transition').no_new_entries(control,profile_policy,now):
            # No unsettled row: do not enter again. Existing active rows above
            # always retain normal monitoring, deadlines and settlement.
            control.update(status='running',reason='Forschungsübergang: keine neuen virtuellen Einstiege',
                           researchTransitionProgress='drained-awaiting-retirement')
        else:
            capital_snapshot(control,None,None,now)
            cost_model=paper_ledger_costs.MODEL if profile_policy and now>=paper_ledger_costs.START else None
            if cost_model:paper_ledger_costs.activate(control,now)
            entered=False
            plan=market.get('plan')
            excluded=control.get('koExcluded') or {}
            blocked=set(excluded.get('isins') or []) if excluded.get('day')==day else set()
            candidates=paper_entry_candidates(selection, blocked)
            # Preserve ranking among eligible candidates, skipping stale,
            # unaffordable, direction-mismatched or unverified KO products.
            # A blocked first choice must not hide a valid lower-ranked one.
            budget = min(control['cash'], (control.get('equity') or control['cash']) *
                         (profile_policy['exposure_fraction'] if profile_policy else 1.))
            choice = ranked_entry_candidate(
                candidates, quotes, market, now, budget, cost_model,
                require_ko=bool(profile_policy and
                    (profile_policy.get('early_impulse') or profile_policy.get('campaign'))))
            q=fresh_quote(quotes.get(choice['isin']),now,choice['isin']) if choice and not choice.get('indicative') and not choice.get('estimated') else None
            healthy=market.get('ready') is True and market.get('priceFresh') is True and finite(market.get('dataAt')) and 0<=now-market['dataAt']<=60000
            entry_key=str([market.get('ruleVersion'),market.get('analysisBarAt'),market.get('direction')])
            if not healthy:
                if not market.get('priceFresh') or not finite(market.get('dataAt')) or not 0<=now-market['dataAt']<=60000:
                    reason='Goldkurs nicht aktuell bestätigt; Quellenzeit prüfen'
                else:
                    details=market.get('analysisWarnings') or [market.get('decisionReason') or 'Analysedaten noch unvollständig']
                    reason='Marktanalyse wartet: '+'; '.join(str(v) for v in details)
            elif not (market.get('session') or {}).get('entryAllowed'):reason='Außerhalb von Bobs Einstiegszeit'
            elif not paper_entry_window(now):
                reason='Paper-Einstieg ausserhalb des 08:00-21:45 Monitorfensters; keine Position ohne anschliessenden Ausstiegsmonitor'
            elif profile_policy and profile_policy.get('early_impulse') and market.get('paperEntrySource')!='early-impulse-paper-v1':
                reason='Frühimpuls-Strategie: '+str(market.get('earlyPaperBlockReason') or 'kein bestätigter 5m/15m-Frühimpuls')
            elif profile_policy and profile_policy.get('early_warning') and market.get('paperEntrySource')!='early-warning-paper-v2':
                reason='Frühwarn-Test: '+str(market.get('warningPaperBlockReason') or 'Keine aktuelle gültige Frühwarnung')
            elif profile_policy and profile_policy.get('two_candle_early') and market.get('paperEntrySource')!='two-candle-5m-paper-v1':
                reason='Zwei-5m-Test: '+str(market.get('twoCandleBlockReason') or 'Keine gültige aktuelle Zwei-Kerzen-Bestätigung')[:200]
            elif not stop_target_audit.valid_plan(plan):
                detail = str((market.get('entryPlanState') or {}).get('reason')
                    or market.get('decisionReason') or 'Stopp-/Zielplan nicht gültig')
                # Preserve granular diagnosis in the two live November PAPER
                # comparisons; the old ledgers keep their established wording.
                reason = ('Einstieg wartet: ' + detail
                    if profile_policy and profile_policy.get('paper_campaign_entry')
                    else 'ABWARTEN: kein bestätigter gültiger Goldplan'
                    if market.get('direction') not in ('LONG','SHORT')
                    else 'Einstieg wartet: ' + detail)
            elif not choice:
                reason=('KO-Schutz: heute ausgeschlossene ISIN; ' if blocked else 'Kein passendes belegtes Produkt: ')+ '; '.join(selection.get('reasons') or ['kein geeigneter neuer Kandidat'])
            elif profile_policy and (profile_policy.get('early_impulse') or profile_policy.get('campaign')) and choice.get('koGuardRequired') is not True:
                reason='Frühimpuls-KO-Schutz: Nur ausdrücklich vollständig geprüfte Produkte zulässig'
            elif choice.get('indicative') or choice.get('estimated'):reason='Unverbindlicher Kandidat: kein virtueller Eurokauf ohne Produktfreigabe'
            elif not q:reason='Geld-/Briefkurs nicht freigegeben · Produkteinstieg gesperrt · '+choice['isin']+': '+str(quote_block_reason(quotes.get(choice['isin']),now,choice['isin']))
            elif choice.get('koGuardRequired') and paper_ko_guard.entry_reason(choice,quotes.get(choice['isin']),market,now)[0]:
                reason='KO-Schutz: '+paper_ko_guard.entry_reason(choice,quotes.get(choice['isin']),market,now)[0]
            elif profile_policy and __import__('paper_portfolios').entry_block_reason(profile_policy,market):
                reason=__import__('paper_portfolios').entry_block_reason(profile_policy,market)
            elif (q['ask']*(1+cost_model['slippageBpsPerSide']/10000)+3*cost_model['feeEurPerOrder'] if cost_model else q['ask'])>min(control['cash'], (control.get('equity') or control['cash'])*
                   (profile_policy['exposure_fraction'] if profile_policy else 1.)):
                reason='Risikobudget reicht nicht für ein ganzes Produktstück einschließlich Kostenreserve' if cost_model else 'Risikobudget reicht nicht für ein ganzes Produktstück'
            elif (control.get('dayProfit') is not None and control.get('dayOpeningEquity') is not None
                  and control['dayOpeningEquity']>0 and control['dayProfit']<=-
                  (profile_policy['daily_loss_fraction'] if profile_policy else .03)*control['dayOpeningEquity']):
                reason='Tagesverlustgrenze für neue virtuelle Einstiege erreicht ('+str(round(100*(profile_policy['daily_loss_fraction'] if profile_policy else .03)))+' %)'
            elif finite(control.get('lastStopBar')) and (not finite(market.get('analysisBarAt')) or market['analysisBarAt']<=control['lastStopBar']):
                reason='Nach Stop-Loss: neue bestätigte Signal-Kerze für Wiedereinstieg abwarten'
            elif control.get('lastEntryKey')==entry_key:reason='Diese Signal-Kerze wurde bereits simuliert'
            elif paper_entry_review.capture(market,choice,quotes.get(choice['isin']),now,False,'Pflichtprüfung',control,profile_policy)['requiredFailures']:
                reason='Einstiegscheckliste: Pflichtprüfung nicht erfüllt; Richtung, Produkt und Originalnachweise prüfen'
            else:
                budget=min(control['cash'], (control.get('equity') or control['cash'])*
                           (profile_policy['exposure_fraction'] if profile_policy else 1.))
                entry_checklist=paper_entry_review.capture(market,choice,quotes.get(choice['isin']),now,True,'Alle bisherigen Einstiegssperren bestanden',control,profile_policy)
                c=new_case(market,choice,quotes.get(choice['isin']),now,cash=budget,cost_model=cost_model,bundle=bundle,
                    max_holding_minutes=int((profile_policy or {}).get('max_holding_minutes',240)))
                c['entryChecklist']=entry_checklist
                # Capture the exact bounded PAPER candidate pool that was
                # checked at this entry, not only the public display Top 3.
                # A verified fourth-ranked entry must remain auditable later.
                c['selectionEvidence']=__import__('paper_evidence_chain').capture_selection(
                    {'choices': candidates}, choice, now)
                if c.get('koGuardRequired'):
                    _,c['koWatch']=paper_ko_guard.entry_reason(choice,quotes.get(choice['isin']),market,now)
                    c['koWatchStatus']='confirmed'
                if profile_policy:
                    c['profile']=profile_policy['id']
                    if profile_policy.get('bob_stop_reentry'):c['exitPolicy']='bob-stop-reentry-v1'
                    if profile_policy.get('early_impulse'):
                        c['entryHypothesis']='early-impulse-paper-v1'
                        c['entrySignalAt']=(market.get('earlyImpulse') or {}).get('barAt')
                        c['entryConfirmedMainTrend']=False
                    c['availableAtEntry']=control['cash']
                    if profile_policy.get('hold_trend'):
                        # Lengthened intraday strategy, never carries past Bob's
                        # recorded 21:45 Europe/Zurich product monitoring limit.
                        local_at=datetime.fromtimestamp(now/1000,ZoneInfo('Europe/Zurich'))
                        close_ms=local_at.replace(hour=21,minute=45,second=0,microsecond=0).timestamp()*1000
                        c['endsAt']=min(now+8*3600000,close_ms)
                        c['trendFollow']=True
                        c['exitPolicy']='trend-follow-v1'
                        c['trendHighWater']=market['price'] if market['direction']=='LONG' else None
                        c['trendLowWater']=market['price'] if market['direction']=='SHORT' else None
                        c['trendReversalBars']=0
                        c['trendExtensions']=0
                if profile_policy and profile_policy.get('campaign'):
                    c['endsAt']=min(c['endsAt'],profile_policy['campaign_end'])
                    c['campaign']=profile_policy.get('campaign_id', 'signal-comparison-20261027')
                    c['entryHypothesis']=market.get('paperEntrySource') or 'confirmed-main'
                    c['entrySignalAt']=(market.get('earlyWarning') or {}).get('signalBarAt') if profile_policy.get('early_warning') else market.get('analysisBarAt')
                entry_control=copy.deepcopy(control)
                entry_control['cash']-=c.get('allocated') or 0
                paper_ledger_costs.apply(entry_control,c)
                inserted=conn.execute('''INSERT INTO bob_paper_cases(id,day,started_at,payload)
                    VALUES(%s,%s,to_timestamp(%s),%s::jsonb) ON CONFLICT DO NOTHING RETURNING id''',
                    (c['id'],day,now/1000,json.dumps(c))).fetchone()
                entered=bool(inserted)
                control.update(lastEntryKey=entry_key,activeCase=c['id'] if inserted else None)
                if inserted:
                    for field in ('cash','realizedProfit','costsDebitedEur'):
                        if field in entry_control:control[field]=entry_control[field]
                    capital_snapshot(control,c,quotes.get(choice['isin']),now)
                reason='Neuer Simulationsfall gespeichert' if inserted else 'Signal bereits dokumentiert'
            if not entered:
                entry_checklist=paper_entry_review.capture(market,choice,quotes.get(choice['isin']) if choice else None,now,False,reason,control,profile_policy)
            control['lastEntryChecklist']=entry_checklist
            # Persist the last trading-window gate separately: the night
            # session overwrites control.reason, but not this redacted code.
            # Never store an ISIN, quote, full blocker text or model profit.
            if profile_policy and profile_policy.get('id') in (
                    'trend800nov', 'normal1000nov', 'ema3000nov', 'noema5000nov',
                    'trend1000dec', 'normal1000dec', 'early1000dec',
                    'early5m1000nov'):
                remember_last_trading_entry_block(
                    control, reason, now, entered=entered)
            control.update(status='running',reason=reason)
            day_update(conn,day,wait=None if entered else reason,now=now,capital=control,checklist=entry_checklist,
                       entry=entry_block_context(market, choice, control)
                         if not entered else None)
        # Preserve original entry/exit evidence; bounded report queries limit reads, not retention.
    conn.execute('UPDATE bob_paper_control SET payload=%s::jsonb WHERE id=1',(json.dumps(control),))

def newer_queued_paper_bundle(current, candidate, now_ms):
    """Take a complete fresher observed bundle, never an inferred or mixed tick.

    Running quote-cache calls can overlap with new upstream observations. Only
    replace a stale worker input with a newer timestamped collector bundle
    that satisfies the unchanged 60-second input-age requirement.
    """
    def closed_15m_at(bundle):
        # An empty/partial late collector snapshot must not replace a usable
        # one just because its spot clock advanced. Never invent missing bars.
        history=bundle.get('history') if isinstance(bundle,dict) else None
        frames=history.get('bars_by_tf') if isinstance(history,dict) else None
        bars=frames.get('15m') if isinstance(frames,dict) else None
        if not isinstance(bars,list) or not bars:
            return None
        for bar in reversed(bars):
            if not isinstance(bar,dict):
                continue
            at=bar.get('openTime')
            if (type(at) in (int,float) and math.isfinite(at) and at>0
                    and bar.get('isOpen') is not True
                    and bar.get('providerIsOpen') is not True
                    and bar.get('estimated') is not True):
                return at
        return None

    def source_at(bundle):
        if not isinstance(bundle,dict):
            return None
        spots=bundle.get('spots')
        if not isinstance(spots,dict) or closed_15m_at(bundle) is None:
            return None
        if spots.get('is_genuine_xauusd_spot') is not True or spots.get('xaus_is_spot') is not True:
            return None
        source=spots.get('spot_price_as_of')
        if not isinstance(source,str):
            return None
        try:
            at=datetime.fromisoformat(source.replace('Z','+00:00'))
            if at.tzinfo is None:
                return None
            ms=at.timestamp()*1000
            return ms if math.isfinite(ms) and ms>0 else None
        except (TypeError,ValueError,OverflowError):
            return None
    if type(now_ms) not in (int,float) or not math.isfinite(now_ms):
        return current
    new_time=source_at(candidate)
    old_time=source_at(current)
    new_bar_at=closed_15m_at(candidate)
    old_bar_at=closed_15m_at(current)
    # A newer spot cannot silently roll back the 15m analysis input.
    if old_bar_at is not None and (new_bar_at is None or new_bar_at<old_bar_at):
        return current
    return (candidate if new_time is not None and 0<=now_ms-new_time<=60000
            and (old_time is None or new_time>old_time) else current)


def study_bundle_handoff_evidence(bundle):
    """Return bounded clocks and the existing deterministic bundle trace.

    This is diagnostic metadata only. It never decides whether a bundle is
    admissible and never exposes prices, products, account data or prompts.
    """
    if not isinstance(bundle,dict):
        return dict(trace='none',sourceAt=None,closed15mAt=None)
    spots=bundle.get('spots')
    source=spots.get('spot_price_as_of') if isinstance(spots,dict) else None
    source_at=None
    if isinstance(source,str):
        try:
            parsed=datetime.fromisoformat(source.replace('Z','+00:00'))
            if parsed.tzinfo is not None:
                value=parsed.timestamp()*1000
                if math.isfinite(value) and value>0:
                    source_at=int(value)
        except (TypeError,ValueError,OverflowError):
            pass
    closed_at=None
    history=bundle.get('history')
    frames=history.get('bars_by_tf') if isinstance(history,dict) else None
    bars=frames.get('15m') if isinstance(frames,dict) else None
    if isinstance(bars,list):
        for bar in reversed(bars):
            if not isinstance(bar,dict):
                continue
            value=bar.get('openTime')
            if (type(value) in (int,float) and math.isfinite(value) and value>0
                    and bar.get('isOpen') is not True
                    and bar.get('providerIsOpen') is not True
                    and bar.get('estimated') is not True):
                closed_at=int(value)
                break
    try:
        trace=__import__('diagnostic_history').trace(bundle)
    except Exception:
        trace='unavailable'
    return dict(trace=trace,sourceAt=source_at,closed15mAt=closed_at)


def print_study_handoff_evidence(marker, outcome, current, candidate, selected,
                                 checked_at_ms):
    """Emit one redacted decision record for actual enqueue/final selection."""
    current_e=study_bundle_handoff_evidence(current)
    candidate_e=study_bundle_handoff_evidence(candidate)
    selected_e=study_bundle_handoff_evidence(selected)
    print(marker+
          ' outcome='+outcome+
          ' checked_at_ms='+str(int(checked_at_ms))+
          ' current_trace='+current_e['trace']+
          ' current_source_at_ms='+str(current_e['sourceAt'])+
          ' current_closed_15m_at_ms='+str(current_e['closed15mAt'])+
          ' candidate_trace='+candidate_e['trace']+
          ' candidate_source_at_ms='+str(candidate_e['sourceAt'])+
          ' candidate_closed_15m_at_ms='+str(candidate_e['closed15mAt'])+
          ' selected_trace='+selected_e['trace']+
          ' selected_source_at_ms='+str(selected_e['sourceAt'])+
          ' selected_closed_15m_at_ms='+str(selected_e['closed15mAt']),
          flush=True)


def rejected_newer_paper_bundle_evidence(current, candidate, now_ms):
    """Explain only a newer-provider-clock candidate rejected by the selector.

    This is bounded, redacted telemetry for diagnosing the final study handoff.
    It reports source/bar clocks and a fixed reason code, never prices, products,
    prompts or account data, and it does not change admission behavior.
    """
    def source_at(bundle):
        spots=bundle.get('spots') if isinstance(bundle,dict) else None
        source=spots.get('spot_price_as_of') if isinstance(spots,dict) else None
        if not isinstance(source,str):
            return None
        try:
            at=datetime.fromisoformat(source.replace('Z','+00:00'))
            if at.tzinfo is None:
                return None
            value=at.timestamp()*1000
            return value if math.isfinite(value) and value>0 else None
        except (TypeError,ValueError,OverflowError):
            return None

    def closed_15m_at(bundle):
        history=bundle.get('history') if isinstance(bundle,dict) else None
        frames=history.get('bars_by_tf') if isinstance(history,dict) else None
        bars=frames.get('15m') if isinstance(frames,dict) else None
        if not isinstance(bars,list):
            return None
        for bar in reversed(bars):
            if not isinstance(bar,dict):
                continue
            at=bar.get('openTime')
            if (type(at) in (int,float) and math.isfinite(at) and at>0
                    and bar.get('isOpen') is not True
                    and bar.get('providerIsOpen') is not True
                    and bar.get('estimated') is not True):
                return at
        return None

    old_time=source_at(current)
    new_time=source_at(candidate)
    if new_time is None or old_time is None or new_time<=old_time:
        return None
    spots=candidate.get('spots') if isinstance(candidate,dict) else None
    new_bar=closed_15m_at(candidate)
    old_bar=closed_15m_at(current)
    if not isinstance(spots,dict) or (spots.get('is_genuine_xauusd_spot') is not True
                                     or spots.get('xaus_is_spot') is not True):
        reason='spot-identity-unverified'
    elif new_bar is None:
        reason='observed-closed-15m-missing'
    elif old_bar is not None and new_bar<old_bar:
        reason='observed-closed-15m-rollback'
    elif type(now_ms) not in (int,float) or not math.isfinite(now_ms):
        reason='check-clock-invalid'
    elif now_ms-new_time<0:
        reason='source-clock-future'
    elif now_ms-new_time>60000:
        reason='source-clock-stale'
    else:
        return None
    return dict(reasonCode=reason,currentSourceAt=int(old_time),
                candidateSourceAt=int(new_time),
                currentClosed15mAt=int(old_bar) if old_bar is not None else None,
                candidateClosed15mAt=int(new_bar) if new_bar is not None else None)


def study_closed_bar_retry_needed(bundle, market, now_ms):
    """Retry once when the evaluator is fresh but its ORIGINAL signal bar is absent.

    This is only a request to re-evaluate a strictly newer, complete, original
    queued bundle. It NEVER approves a study input, adds a candle, changes a
    broker quote or labels a synthetic value as observed.
    """
    if (not isinstance(market, dict) or market.get('ready') is not True
            or market.get('priceFresh') is not True
            or not finite(now_ms)):
        return False
    timeframe=('5m' if market.get('entryTiming') in
               ('five-minute-confirmation', 'two-minute-follow-through-v1')
               else '15m')
    from paper_shadow_studies import original_input
    observed=original_input(bundle,market,now_ms,timeframe)
    stamp=observed.get('sourceAt')
    return (observed.get('closed15mMatched') is False
            and finite(stamp) and finite(market.get('dataAt'))
            and abs(stamp-market['dataAt'])<=2000
            and 0<=now_ms-stamp<=60000)


def refresh_original_study_input(bundle, market, settings, latest, analyze, clock,
                                 evidence_phase='analysis'):
    """At the final study handoff, prefer one queued fresher ORIGINAL snapshot.

    Quote/audit/portfolio work may outlive the input's 60-second admission
    window after the first analysis. Recheck only an already queued complete
    observed bundle, at most once, without fetching, mixing snapshots or
    changing any freshness/identity gate.
    """
    observed_now=clock()
    stamp=market.get('dataAt')
    retry=(market.get('ready') is False or market.get('priceFresh') is False
           or not finite(stamp) or not 0<=observed_now-stamp<=45000
           or study_closed_bar_retry_needed(bundle,market,observed_now))
    latest_error=None
    try:
        queued=latest()
    except Exception as exc:
        # Evidence must never make an otherwise valid handoff fail. Preserve
        # the pre-existing retry-path failure while keeping the no-retry path
        # observational only.
        if retry:
            raise
        queued=None
        latest_error=type(exc).__name__
    candidate=(newer_queued_paper_bundle(bundle,queued,observed_now)
               if retry else bundle)
    evidence_prefix=('BOB_STUDY_FINAL_SELECTION phase='+evidence_phase+
                     ' retry_required='+str(int(retry)))
    if latest_error:
        evidence_prefix+=' latest_error='+latest_error
    print_study_handoff_evidence(
        evidence_prefix,
        'reused' if candidate is not bundle else 'retained',
        bundle,queued,candidate,observed_now)
    if retry:
        if candidate is not bundle:
            return candidate,analyze(candidate,settings,priority=2)
    return bundle,market


def analyze_latest_bundle(bundle, settings, latest, analyze, clock):
    """At most one re-evaluation of a newer complete observed bundle.

    Never combine spot/analysis from different snapshots, relabel timestamps,
    interpolate a gap, or rerun a portfolio against a previous source clock.
    """
    market=analyze(bundle,settings,priority=2)
    return refresh_original_study_input(
        bundle,market,settings,latest,analyze,clock)


def quote_focus(products, market):
    """Warm current-direction quotes BEFORE entry; never authorize an entry.

    The original Top-3 slice could leave a fourth valid SHORT without a timely
    issuer bid/ask when the first three were missing, stale or terminal. The
    common four-slot quote scheduler still enforces its request bounds.
    """
    if market.get('ready') is not True or market.get('priceFresh') is not True:
        return []
    side = market.get('direction')
    if side not in ('LONG', 'SHORT'):
        side = (market.get('entryPreparation') or {}).get('direction')
    if side not in ('LONG', 'SHORT'):
        trend = market.get('trendContext') or {}
        if trend.get('available') is True and trend.get('intact') is True:
            side = trend.get('direction')
    if side not in ('LONG', 'SHORT'):
        return []
    return [p['isin'] for p in products
            if isinstance(p, dict) and isinstance(p.get('isin'), str)
            and p['isin'] and p.get('productDirection') == side
            and p.get('knockedOut') is not True
            and not (isinstance(p.get('quote'), dict)
                and p['quote'].get('productVerified') is True
                and (p['quote'].get('metadata') or {}).get('status') not in (None, 1))
            and not re.search(r'\b(?:faktor|factor)\b',
                              str(p.get('name') or ''), re.I)]


def latest_paper_bundle():
    with _guard:
        # HTTP/background arrivals are ordered by collection time, not by the
        # provider's original spot clock. Keep the newest complete ORIGINAL
        # separately so a later request carrying an older provider snapshot
        # cannot hide the fresher candidate from the final study handoff.
        return _study_latest if _study_latest is not None else _latest


def late_risk_retry_bundle(current, candidate, now_ms):
    """Return one newer verified snapshot for a paper-only late retry, else None."""
    selected=newer_queued_paper_bundle(current,candidate,now_ms)
    return selected if selected is not current else None


# Independent bounded worker: product network calls never delay /background or Push.
_guard=threading.Lock();_latest=None;_study_latest=None;_thread=None
_bundle_generation=0
_study_enqueue_observations=[]
_bundle_ready=quote_updates.updates
_pool=None;_pending={};_quotes={};_requested={}
_observed_snapshot={}


def quality_generation_pending(last_generation, current_generation):
    """True only for a market bundle generation not yet studied locally.

    Product quote completions deliberately wake the paper worker so virtual
    product prices can progress.  During a zero-downtime deploy, however, the
    draining instance no longer receives collector bundles while its pending
    quote futures can still complete.  Re-running the original-input study for
    that unchanged local bundle would manufacture stale cycles even though the
    replacement instance already has a newer original snapshot.
    """
    return (isinstance(current_generation, int) and
            current_generation > last_generation)


def expired_local_quality_generation(last_generation, current_generation,
                                     analyzed_bundle, candidate_bundle,
                                     analysis_checked_at, now_ms):
    """Identify one queued generation that expired before quality analysis.

    During a zero-downtime rollout the draining process can retain the shared
    advisory lock request after HTTP traffic moved to its replacement.  Its
    process-local candidate then has no way to see the replacement's newer
    enqueues.  Do not turn that delayed duplicate into a new original-invalid
    study cycle.  Missing, future and malformed clocks are deliberately left
    to the existing fail-closed input classifier.
    """
    if not quality_generation_pending(last_generation, current_generation):
        return False
    analyzed_at=study_bundle_handoff_evidence(analyzed_bundle)['sourceAt']
    candidate_at=study_bundle_handoff_evidence(candidate_bundle)['sourceAt']
    return (finite(analysis_checked_at) and finite(now_ms)
            and finite(analyzed_at) and finite(candidate_at)
            and analysis_checked_at-analyzed_at > 60000
            and now_ms-candidate_at > 60000)


def next_quality_generation(current, selected, generation):
    """Advance only when the admissible study candidate actually changed."""
    return generation + 1 if selected is not current else generation
def observed_quotes(products):
    """Read completed raw issuer observations without network work or paper projection."""
    with _guard:
        return {p['isin']: copy.deepcopy(_observed_snapshot[p['isin']])
                for p in products if p.get('isin') in _observed_snapshot}

def quote_cache(products, active, now, preferred=()):
    global _pool, _observed_snapshot
    if _pool is None:_pool=ThreadPoolExecutor(max_workers=4,thread_name_prefix='bob-paper-quotes')
    for isin,future in list(_pending.items()):
        if not future.done():continue
        try:_quotes[isin]=future.result()
        except Exception as exc:print('BOB_PAPER quote_failed='+type(exc).__name__,flush=True)
        del _pending[isin]
    active_isins=active if isinstance(active,(list,tuple,set)) else [active] if active else []
    isins=list(dict.fromkeys([i for i in active_isins if i]+[p.get('isin') for p in products if p.get('isin')]))
    quote_updates.updates.track(isins)
    from product_quotes import get_quote
    # Oldest request first: slow sources must not repeatedly monopolize the
    # four slots just because their products occur first in the uploaded list.
    # Active positions retain priority among equally due requests.
    from product_repair_learning import request_order
    order_args=([isin for isin in isins if isin not in _pending], active_isins, _requested, now)
    due=request_order(*order_args, preferred=preferred) if preferred else request_order(*order_args)
    for isin in due:
        if len(_pending)>=4:break
        if now-_requested.get(isin,0)>=30000:
            _requested[isin]=now;_pending[isin]=_pool.submit(get_quote,isin)
            _pending[isin].add_done_callback(lambda future, key=isin: quote_updates.completed(key, future))
    by_isin={p['isin']:p.get('quote') for p in products if p.get('isin')}
    # Primary issuer work is limited to four products per cycle. Completed
    # backup observations must not wait for that slow rotation to reach the
    # ledgers (ten products otherwise take at least three 30-second cycles).
    # apply() is nonblocking and shares the bounded 30-second source cache.
    from comdirect_quotes import apply as refresh_backup
    from swissquote_quotes import apply as refresh_third_source
    from leverage_backup import apply as refresh_leverage
    from comdirect_fields import apply as refresh_fields
    from hybrid_product_price import apply as refresh_calculated_price
    observations={}
    observed={}
    for isin in isins:
        raw=_quotes.get(isin,by_isin.get(isin))
        # Independently harvest the shared nonblocking source cache even while
        # all issuer slots are occupied. Identity checks remain in each parser.
        from product_source_recovery import enrich
        recovery=[]
        raw=enrich('comdirect-terms',isin,refresh_fields,raw if isinstance(raw,dict) else {'isin':isin},recovery)
        refreshed=enrich('comdirect-quote',isin,refresh_backup,raw,recovery)
        refreshed=enrich('swissquote-quote',isin,refresh_third_source,refreshed,recovery)
        # Push receives the same refreshed source evidence, before paper-only
        # price projection. Publish a complete batch atomically below.
        if isinstance(refreshed, dict):
            refreshed = refresh_leverage(refreshed)
            observed[isin] = copy.deepcopy(refreshed)
            observations[isin] = refresh_calculated_price(copy.deepcopy(refreshed))
        else:
            observations[isin] = refreshed
        if recovery:
            # Optional source failures remain visible in diagnostics, but do
            # not demote verified issuer quotes in either paper or push data.
            # They also never turn an incomplete primary quote into a valid one.
            if isinstance(observations.get(isin), dict):
                observations[isin]['sourceRecovery']=copy.deepcopy(recovery)
            if isin in observed:
                observed[isin]['sourceRecovery']=copy.deepcopy(recovery)
    with _guard:
        _observed_snapshot = observed
    return observations

# Morning research-only preparation. Never creates/changes paper positions,
# delivers a push, enables an order, or certifies an executable DEGIRO quote.
_PREFLIGHT_LOCK = threading.Lock()
_PREFLIGHT_THREAD = None


def preflight_once(database, now_ms=None):
    """Refresh stored screenshot product evidence during 07:30–08:00 Zurich.

    This uses the SAME bounded issuer caches, validator and audit used after
    08:00, but deliberately does not call any simulation or trade method.
    """
    current_clock = now_ms is None
    now_ms = int(time.time()*1000) if current_clock else now_ms
    if background_push.degiro_session(now_ms) != 'preparation':
        return {'state': 'paused', 'auditUpdated': False, 'ordersEnabled': False}
    with database() as conn:
        acquired = conn.execute('SELECT pg_try_advisory_xact_lock(72610408)').fetchone()
        if not acquired or acquired[0] is not True:
            return {'state': 'busy', 'auditUpdated': False, 'ordersEnabled': False}
        feed = conn.execute('SELECT payload FROM bob_paper_products WHERE id=1').fetchone()
        evidence = feed[0] if feed else {}
        if (not isinstance(evidence, dict)
                or evidence.get('listOrigin') != 'degiro-screenshot'
                or not evidence.get('listUploadedAt')
                or not any(p.get('isin') for p in evidence.get('products') or []
                           if isinstance(p, dict))):
            return {'state': 'waiting-for-screenshot', 'auditUpdated': False, 'ordersEnabled': False}
        # Advance shared quote-cache requests over repeated, bounded iterations.
        # Result may be missing/closed/stale before issuer opening: that is not
        # converted to a valid quote or an executable broker price.
        observations = quote_cache(evidence['products'], [], now_ms)
        from degiro_product_audit import store as store_audit
        with conn.transaction():
            store_audit(conn, evidence, observations, int(time.time()*1000) if current_clock else now_ms)
        conn.commit()
        return {'state': 'research-only', 'auditUpdated': True, 'ordersEnabled': False}



def audit_offhours_once(database, now_ms=None):
    """Record missing proof for one newly imported screenshot generation off-hours.

    The ordinary issuer refresh remains restricted to the existing preparation
    and trading paths. For a new list generation this creates a fail-closed
    audit using *no* quote observations. For an existing generation it may only
    change the display context; stored product evidence and source clocks stay
    untouched. It neither fetches providers nor performs orders. One advisory-
    locked write per generation/context avoids periodic database growth.
    """
    now_ms = int(time.time()*1000) if now_ms is None else now_ms
    if background_push.degiro_session(now_ms) in ('trading', 'preparation'):
        return {'state': 'paused', 'auditUpdated': False, 'ordersEnabled': False}
    result = None
    with database() as conn:
        with conn.transaction():
            locked = conn.execute('SELECT pg_try_advisory_xact_lock(72610408)').fetchone()
            if not locked or locked[0] is not True:
                return {'state': 'busy', 'auditUpdated': False, 'ordersEnabled': False}
            feed = conn.execute('SELECT payload FROM bob_paper_products WHERE id=1').fetchone()
            evidence = feed[0] if feed else {}
            if (not isinstance(evidence, dict)
                    or evidence.get('listOrigin') != 'degiro-screenshot'
                    or not evidence.get('listUploadedAt')
                    or not any(isinstance(p, dict) and p.get('isin')
                               for p in evidence.get('products') or [])):
                return {'state': 'waiting-for-screenshot', 'auditUpdated': False, 'ordersEnabled': False}
            from degiro_product_audit import load as load_audit
            latest_report = load_audit(conn, now_ms)
            # Previously the once-per-generation rule left every Sunday on
            # Friday's old audit schema even after a safe reference feature was
            # deployed. Upgrade the *display-only* market context at most once
            # per off-hours phase; never re-date or refresh product quotes.
            from degiro_product_audit import store as store_audit, ZURICH
            local = datetime.fromtimestamp(now_ms/1000, ZURICH)
            expected_context = ('DEGIRO-Wochenende · letzter datierter Handelswert bleibt historisch'
                                if local.weekday()>=5
                                else 'Handelszeit und Quellzeit je Produkt getrennt prüfen')
            if latest_report and latest_report.get('listUploadedAt') == evidence['listUploadedAt']:
                if latest_report.get('marketContext') == expected_context:
                    return {'state': 'already-checked', 'auditUpdated': False, 'ordersEnabled': False}
                # The Zurich night/weekend boundary changes display context,
                # not product evidence. Rebuilding with an empty quote map
                # would erase issuer identity, terms and original quote clocks
                # that were already stored for this exact list generation.
                # Preserve the original audit/check timestamps and every item;
                # only migrate the explicitly display-only context field.
                report = copy.deepcopy(latest_report)
                report['marketContext'] = expected_context
                conn.execute("""UPDATE bob_degiro_product_audit
                                SET payload=jsonb_set(payload, '{marketContext}',
                                                     to_jsonb(%s::text), true)
                                WHERE id=1""", (expected_context,))
                import product_repair_learning
                product_repair_learning.install(report)
                result = {'state': 'context-only', 'auditUpdated': True, 'ordersEnabled': False}
            else:
                store_audit(conn, evidence, {}, now_ms)
                result = {'state': 'evidence-only', 'auditUpdated': True, 'ordersEnabled': False}
        conn.commit()
    return result


def _preflight_loop(database, wait=time.sleep):
    """Idle outside preparation. Exact 07:30 and 08:00 boundaries are bounded."""
    while True:
        phase = background_push.degiro_session()
        if phase == 'preparation':
            try:
                outcome = preflight_once(database)
                print('BOB_PRODUCT_PREFLIGHT state='+outcome['state'], flush=True)
            except Exception as exc:
                # Never print source payload, ISIN, broker identity or credentials.
                print('BOB_PRODUCT_PREFLIGHT error='+type(exc).__name__, flush=True)
            wait(30)
        else:
            # The ordinary paper worker pauses off-hours; record the *new*
            # screenshot's missing-proof state once, without provider calls.
            # Product detail validity is established only by later real quotes.
            try:
                if phase in ('night', 'weekend'):
                    outcome = audit_offhours_once(database)
                    if outcome['auditUpdated']:
                        print('BOB_PRODUCT_PREFLIGHT state=evidence-only', flush=True)
                    if phase == 'weekend':
                        # Only unresolved leverage fields from the latest owned
                        # handset run. No new screenshot or DEGIRO login.
                        from weekend_leverage_followup import once as research_leverage
                        result = research_leverage(database)
                        if result['checked']:
                            print('BOB_WEEKEND_LEVERAGE state=research-only checked='+str(result['checked']),flush=True)
            except Exception as exc:
                print('BOB_PRODUCT_PREFLIGHT error='+type(exc).__name__, flush=True)
            wait(max(1, min(300, background_push.degiro_seconds_to_transition())))


def start_preflight(database):
    """One read-only morning worker on the existing push service."""
    global _PREFLIGHT_THREAD
    with _PREFLIGHT_LOCK:
        if _PREFLIGHT_THREAD and _PREFLIGHT_THREAD.is_alive():
            return False
        _PREFLIGHT_THREAD = threading.Thread(
            target=_preflight_loop, args=(database,), daemon=True,
            name='bob-product-preflight')
        _PREFLIGHT_THREAD.start()
    return True


def _worker(db):
    import paper_shadow_feed as shadow_feed
    import paper_family_marker
    import owner_product_evidence
    last_quality_generation=0
    while True:
        simulation_paused = __import__('os').environ.get('BOB_SIMULATION_PAUSED') == '1'
        _bundle_ready.wait(timeout=30)
        with _guard:
            _bundle_ready.clear()
            bundle=_latest
        if bundle and background_push.degiro_session() == 'trading':
            comparisons = []
            feed_changed = feed_committed = False
            try:
                # Marker context exits only AFTER the database context.
                with paper_family_marker.batch() as family_trace, db() as conn:
                    if conn.execute('SELECT pg_try_advisory_xact_lock(72610408)').fetchone()[0]:
                        import research_restart
                        try:
                            with conn.transaction():
                                if not simulation_paused:
                                    research_restart.start(conn,time.time()*1000)
                        except Exception as restart_exc:
                            print("BOB_QUALITY_RESTART error="+type(restart_exc).__name__,flush=True)
                        product_ticket=owner_product_evidence.begin_read()
                        feed=conn.execute('SELECT payload,synced_at FROM bob_paper_products WHERE id=1').fetchone()
                        fallback_feed = False
                        if feed and not any(p.get('isin') for p in feed[0]['products']):feed=None
                        if not feed:
                            legacy=conn.execute('''SELECT selection_evidence FROM subscriptions WHERE selection_evidence IS NOT NULL
                                AND EXISTS (SELECT 1 FROM jsonb_array_elements(COALESCE(selection_evidence->'products','[]'::jsonb)) AS product
                                            WHERE COALESCE(product->>'isin','') <> '')
                                ORDER BY updated_at DESC LIMIT 1''').fetchone()
                            if legacy and any(p.get('isin') for p in legacy[0].get('products',[]) if isinstance(p,dict)):
                                synced=sync(conn,legacy[0]);feed=(legacy[0],)
                                fallback_feed=True
                                feed_changed=synced.get('ok') is True and not synced.get('preserved')
                        if not feed:
                            # Identified by the user's October 7 DEGIRO/BNP screenshots;
                            # all mutable values still need the live quote/term pipeline.
                            known=dict(products=[dict(isin='DE000PJ9NCK0',name='GOLD Unlimited Long',productDirection='LONG',isinConfirmed=True)])
                            synced=sync(conn,known);feed=(known,)
                            fallback_feed=True
                            feed_changed=synced.get('ok') is True and not synced.get('preserved')
                        evidence=feed[0]
                        import paper_portfolios
                        active_cases={} if simulation_paused else paper_portfolios.active_cases(conn)
                        now=time.time()*1000
                        settings=dict(timeframe='15m',trailAtr=1.5,learningPolicy=rule_learning.policy(conn))
                        import handset_planning
                        try:
                            with conn.transaction():
                                # This evaluator consumes only the stored config and revision.
                                # The handset report separately resolves account proof and result freshness.
                                table = conn.execute("SELECT to_regclass('bob_handset_planning')").fetchone()
                                plan = None
                                if table and table[0]:
                                    plan = conn.execute(
                                        'SELECT config,revision FROM bob_handset_planning WHERE id=1'
                                    ).fetchone()
                            settings['handsetPlanSettings'] = (plan[0] or {}) if plan else {}
                            settings['handsetPlanRevision'] = plan[1] if plan else 0
                        except Exception as exc:
                            print('BOB_HANDSET_CONFIG error='+type(exc).__name__,flush=True)
                        active_isins=[c['product']['isin'] for c in active_cases.values() if c.get('product',{}).get('isin')]
                        try:
                            with conn.transaction():active_isins+=ranking_lifecycle.active_isins(conn)
                            if not simulation_paused:
                                with conn.transaction():active_isins+=paper_stop_study.active_isins(conn)
                                with conn.transaction():active_isins+=__import__("paper_entry_exit_comparison").active_isins(conn)
                                with conn.transaction():active_isins+=__import__("risk_paper").active_isins(conn)
                                with conn.transaction():
                                    shadow_positions=conn.execute("SELECT payload FROM bob_shadow_study_control WHERE study=%s",("product-e2e",)).fetchone()
                                    if shadow_positions and (shadow_positions[0].get("position") or {}).get("isin"):
                                        active_isins.append(shadow_positions[0]["position"]["isin"])
                        except Exception as exc:print('BOB_RANKING_EXITS lookup_error='+type(exc).__name__,flush=True)
                        import product_repair_learning
                        previous_audit = {}
                        saved = None
                        audit_context = {}
                        try:
                            with conn.transaction():
                                import degiro_product_audit
                                saved=degiro_product_audit.load(conn, now, source_context=audit_context)
                            # All audit writers hold the same transaction advisory lock.
                            previous_audit = {'previous': saved, 'previous_source_context': audit_context}
                            # The row predates this transaction's audit write.
                            if saved:
                                from product_audit_external import submit_committed
                                submit_committed(saved, None if fallback_feed else evidence,
                                                 audit_context.get('auditFeedBinding'), observed_quotes)
                            product_repair_learning.install(saved or {},now)
                        except Exception:
                            product_repair_learning.install({})
                        # Optional metadata is isolated from the learning catch.
                        # No feed/audit written in this transaction is a source.
                        if not fallback_feed:
                            owner_product_evidence.observe_loaded(product_ticket,saved,evidence,now,
                                feed_written_at=feed[1] if len(feed)>1 else None, audit_context=audit_context)
                        quotes=quote_cache(evidence['products'],active_isins,now)
                        # Reuse a complete newer collector snapshot only if it
                        # already arrived; never fetch or change a source clock.
                        with _guard:
                            queued_bundle=_latest
                        fresh=newer_queued_paper_bundle(bundle,queued_bundle,time.time()*1000)
                        if fresh is not bundle:
                            bundle=fresh
                            print('BOB_PAPER reused_newer_observed_bundle=1',flush=True)
                        # Keep optional risk evaluation before the final analysis:
                        # its runtime must not age a prepared entry snapshot.
                        try:
                            with conn.transaction():
                                risk_now=time.time()*1000
                                risk_quotes={isin:paper_quote(q,risk_now,isin) for isin,q in quotes.items()}
                                if not simulation_paused:
                                    __import__('risk_paper').tick(conn,bundle,evidence,risk_quotes,risk_now)
                        except Exception as exc:
                            print('BOB_RISK_PAPER error='+type(exc).__name__,flush=True)
                        bundle,market=analyze_latest_bundle(bundle,settings,latest_paper_bundle,
                            background_push.analyze,lambda:time.time()*1000)
                        analysis_checked_at=time.time()*1000
                        # Work started before analysis may already be complete:
                        # harvest it now instead of waiting another collector cycle.
                        quotes=quote_cache(evidence['products'],active_isins,time.time()*1000,
                                           preferred=quote_focus(evidence['products'],market))
                        # Source refresh may fetch newer timestamps. Audit against
                        # completion time, never the clock from before those reads.
                        now=time.time()*1000
                        # Evaluate ONLY the active screenshot list against the
                        # already refreshed quotes. Audit failure must never roll
                        # back paper positions, stop logic or signal delivery.
                        conn.execute('SAVEPOINT bob_degiro_audit')
                        try:
                            import degiro_product_audit
                            degiro_product_audit.store(conn,evidence,quotes,now,**previous_audit)
                            conn.execute('RELEASE SAVEPOINT bob_degiro_audit')
                        except Exception as audit_exc:
                            conn.execute('ROLLBACK TO SAVEPOINT bob_degiro_audit')
                            conn.execute('RELEASE SAVEPOINT bob_degiro_audit')
                            print('BOB_PRODUCT_AUDIT error='+type(audit_exc).__name__,flush=True)
                        precision_quotes=dict(quotes)
                        try:
                            with conn.transaction():
                                handset_planning.tick(conn,evidence,quotes,market,bundle,time.time()*1000)
                        except Exception as exc:
                            print('BOB_HANDSET_PLAN error='+type(exc).__name__,flush=True)
                        quotes={isin:paper_quote(q,now,isin) for isin,q in quotes.items()}
                        # Original four paper policies consume unchanged confirmed direction.
                        selection=dict(choices=[],reasons=[])
                        ranking_policy=ranking_learning.policy(conn)
                        precision_due=now%(2*3600000)<=300000
                        if market.get('ready') and market.get('direction') in ('LONG','SHORT'):
                            request={**evidence,'quotes':quotes,'market':market,'bundle':bundle,'rankingPolicy':ranking_policy}
                            p=evaluator_runtime.run(['node',str(Path(__file__).with_name('paper_selection.js'))],input=json.dumps(request),
                                             text=True,capture_output=True,timeout=6,check=True,priority=2)
                            selection=json.loads(p.stdout)
                        try:
                            with conn.transaction():
                                import product_precision
                                product_precision.capture(conn,market,selection,precision_quotes,bundle.get('spots'),time.time()*1000)
                                if not simulation_paused:
                                    ranking_learning.capture(conn,market,selection,precision_quotes,bundle.get('spots'),time.time()*1000,simulation_quotes=quotes)
                                ranking_lifecycle.tick(conn,market,quotes,int(time.time()*1000))
                        except Exception as exc:print('BOB_PRECISION_CAPTURE error='+type(exc).__name__,flush=True)
                        # Owner-requested temporary freeze: commit only the preceding product/audit work.
                        # Do not advance, close, retire, or backfill any virtual ledger.
                        if simulation_paused:
                            conn.commit()
                            feed_committed=feed_changed
                            print('BOB_PAPER paused=owner-storage-pause',flush=True)
                            continue
                        # Independent extra research account receives its own direction
                        # and derived stop/target; same exact product validator and quotes.
                        early_market=paper_portfolios.early_paper_market(market,now)
                        early_selection=dict(choices=[],reasons=['Kein freigegebenes Produkt zur Frühwarnung'])
                        if ('early100' not in active_cases and
                            early_market.get('paperEntrySource')=='early-impulse-paper-v1'):
                            request={**evidence,'quotes':quotes,'market':early_market,'bundle':bundle}
                            try:
                                p=evaluator_runtime.run(['node',str(Path(__file__).with_name('paper_selection.js'))],
                                    input=json.dumps(request),text=True,capture_output=True,timeout=6,
                                    check=True,priority=2)
                                early_selection=json.loads(p.stdout)
                            except Exception as early_exc:
                                early_selection['reasons']=['Frühimpuls-Produktprüfung nicht verfügbar: '+type(early_exc).__name__]
                                print('BOB_EARLY_PAPER_SELECTION error='+type(early_exc).__name__,flush=True)
                        warning_market=paper_portfolios.warning_paper_market(market,now)
                        warning_selection=dict(choices=[],reasons=['Kein freigegebenes Frühwarnprodukt'])
                        if warning_market.get('paperEntrySource'):
                            try:
                                request={**evidence,'quotes':quotes,'market':warning_market,'bundle':bundle,'rankingPolicy':ranking_policy}
                                p=evaluator_runtime.run(['node',str(Path(__file__).with_name('paper_selection.js'))],
                                    input=json.dumps(request),text=True,capture_output=True,timeout=6,check=True,priority=2)
                                warning_selection=json.loads(p.stdout)
                            except Exception as exc:
                                warning_selection['reasons']=['Frühwarn-Produktauswahl nicht verfügbar: '+type(exc).__name__]
                        # Separate 2x5m prospect: only a fresh original-candle
                        # signal may drive this one paper ledger. Never add
                        # its direction or selection to the main signal.
                        two_candle_market=paper_portfolios.two_candle_paper_market(market,now)
                        two_candle_selection=dict(choices=[],reasons=['Kein passendes belegtes Produkt für den Zwei-5m-Test'])
                        if (two_candle_market.get('paperEntrySource') == 'two-candle-5m-paper-v1'
                                and 'early5m1000nov' not in active_cases):
                            try:
                                request={**evidence,'quotes':quotes,'market':two_candle_market,
                                         'bundle':bundle,'rankingPolicy':ranking_policy,
                                         'twoCandlePaper':True}
                                p=evaluator_runtime.run(
                                    ['node',str(Path(__file__).with_name('paper_selection.js'))],
                                    input=json.dumps(request),text=True,capture_output=True,
                                    timeout=6,check=True,priority=2)
                                two_candle_selection=json.loads(p.stdout)
                            except Exception as exc:
                                two_candle_selection['reasons']=[
                                    'Zwei-5m-Produktauswahl nicht verfügbar: '+type(exc).__name__]
                                print('BOB_TWO_CANDLE_PAPER_SELECTION error='+type(exc).__name__,
                                      flush=True)
                        input_observations=[]
                        outcomes=paper_portfolios.run_all(conn,bundle,market,selection,quotes,
                                                          time.time()*1000,settings,active_cases,
                                                          early_market=early_market,early_selection=early_selection,
                                                          input_observations=input_observations,
                                                          warning_market=warning_market,warning_selection=warning_selection,
                                                          two_candle_market=two_candle_market,
                                                          two_candle_selection=two_candle_selection)
                        # Prospective separate MODEL trials cannot overwrite a
                        # primary 800/1000 simulation or broker quote evidence.
                        conn.execute('SAVEPOINT bob_model_paper')
                        try:
                            import model_paper_trial
                            model_paper_trial.tick(conn,market,bundle,evidence,time.time()*1000)
                            conn.execute('RELEASE SAVEPOINT bob_model_paper')
                        except Exception as model_exc:
                            conn.execute('ROLLBACK TO SAVEPOINT bob_model_paper')
                            conn.execute('RELEASE SAVEPOINT bob_model_paper')
                            print('BOB_MODEL_PAPER error='+type(model_exc).__name__,flush=True)
                        try:
                            with conn.transaction():paper_stop_study.tick(conn,market,quotes,time.time()*1000)
                        except Exception as exc:print('BOB_STOP_STUDY error='+type(exc).__name__,flush=True)
                        # Observational research MUST NOT interrupt existing paper ledgers.
                        # A PostgreSQL savepoint contains all collector failures.
                        conn.execute('SAVEPOINT bob_zukunft_capture')
                        try:
                            import zukunft_capture
                            zukunft_capture.record(conn,market,selection,quotes,time.time()*1000)
                            conn.execute('RELEASE SAVEPOINT bob_zukunft_capture')
                        except Exception as capture_error:
                            conn.execute('ROLLBACK TO SAVEPOINT bob_zukunft_capture')
                            conn.execute('RELEASE SAVEPOINT bob_zukunft_capture')
                            print('BOB_ZUKUNFT capture_error='+type(capture_error).__name__,flush=True)
                        # Quote and portfolio work can overlap the next collector cycle.
                        # Re-evaluate only the virtual risk paper on one strictly newer,
                        # complete observed snapshot; all provider-open guards stay intact.
                        try:
                            with _guard:
                                late_candidate=_latest
                            late_bundle=late_risk_retry_bundle(bundle,late_candidate,time.time()*1000)
                            if late_bundle is not None:
                                with conn.transaction():
                                    __import__('risk_paper').tick(conn,late_bundle,evidence,quotes,time.time()*1000)
                                print('BOB_RISK_PAPER retried_newer_observed_bundle=1',flush=True)
                        except Exception as late_risk_exc:
                            print('BOB_RISK_PAPER late_retry_error='+type(late_risk_exc).__name__,flush=True)
                        # The original quality campaign runs after slower quote/audit/
                        # portfolio work. Its earlier valid snapshot can age beyond 60s
                        # while a newer complete collector bundle is already queued.
                        # Refresh only this spot-reference study input; product selection,
                        # paper ledgers and live signal decisions keep their exact snapshot.
                        with _guard:
                            quality_generation=_bundle_generation
                            quality_candidate=_study_latest
                        if quality_generation_pending(
                                last_quality_generation, quality_generation):
                            quality_started_at=time.time()*1000
                            if expired_local_quality_generation(
                                    last_quality_generation,quality_generation,
                                    bundle,quality_candidate,
                                    analysis_checked_at,quality_started_at):
                                quality_evidence=study_bundle_handoff_evidence(
                                    quality_candidate)
                                print('BOB_QUALITY_RESEARCH '+
                                      'skipped_expired_local_generation=1'+
                                      ' source_at_ms='+str(quality_evidence['sourceAt'])+
                                      ' checked_at_ms='+str(int(quality_started_at)),
                                      flush=True)
                                last_quality_generation=quality_generation
                            else:
                                quality_bundle,quality_market=bundle,market
                                quality_input_checked_at=analysis_checked_at
                                try:
                                    quality_bundle,quality_market=refresh_original_study_input(
                                        bundle,market,settings,lambda:quality_candidate,
                                        background_push.analyze,lambda:time.time()*1000,
                                        evidence_phase='quality-final')
                                    if quality_bundle is not bundle:
                                        quality_input_checked_at=time.time()*1000
                                        print('BOB_QUALITY_RESEARCH reused_newer_observed_bundle=1',flush=True)
                                except Exception as refresh_exc:
                                    print('BOB_QUALITY_RESEARCH refresh_error='+type(refresh_exc).__name__,flush=True)
                                try:
                                    with conn.transaction():
                                        with _guard:
                                            quality_worker_observations=tuple(
                                                _study_enqueue_observations)
                                        quality_checked_at=time.time()*1000
                                        if quality_market.get('priceFresh') is not True:
                                            quality_evidence=study_bundle_handoff_evidence(quality_bundle)
                                            print('BOB_STUDY_QUALITY_INPUT '+
                                                  'trace='+quality_evidence['trace']+
                                                  ' source_at_ms='+str(quality_evidence['sourceAt'])+
                                                  ' closed_15m_at_ms='+str(quality_evidence['closed15mAt'])+
                                                  ' checked_at_ms='+str(int(quality_checked_at))+
                                                  ' ready='+str(quality_market.get('ready'))+
                                                  ' price_fresh='+str(quality_market.get('priceFresh')),
                                                  flush=True)
                                        research_restart.tick(
                                            conn,quality_bundle,quality_market,
                                            quality_checked_at,outcomes,
                                            quality_worker_observations,
                                            input_checked_at=quality_input_checked_at)
                                    last_quality_generation=quality_generation
                                except Exception as research_exc:
                                    print('BOB_QUALITY_RESEARCH error='+type(research_exc).__name__,flush=True)
                        conn.commit()
                        feed_committed=feed_changed
                        # A post-commit observation of the exact input quality passed
                        # to each virtual account. Failure never changes paper ledgers.
                        try:
                            import paper_input_evidence
                            paper_input_evidence.capture(bundle,input_observations,time.time()*1000)
                        except Exception:
                            print('BOB_PAPER_INPUT_AUDIT unavailable',flush=True)
                        # Durable normal ledgers are already COMMITTED before
                        # any optional full-evidence study writes begin. A
                        # study failure cannot roll them back or forge fills.
                        try:
                            import paper_shadow_studies
                            with conn.transaction():
                                paper_shadow_studies.tick(
                                    conn,bundle,market,selection,quotes,time.time()*1000)
                        except Exception as shadow_exc:
                            print('BOB_SHADOW_STUDIES error='+type(shadow_exc).__name__,flush=True)
                        try:
                            with conn.transaction():
                                __import__('paper_entry_exit_comparison').tick(
                                    conn,bundle,market,selection,warning_market,warning_selection,quotes,int(time.time()*1000))
                        except Exception as comparison_exc:
                            print('BOB_ENTRY_EXIT_COMPARISON error='+type(comparison_exc).__name__,flush=True)
                        # Optional original-spot-only warning study, isolated after
                        # committed account ledgers. No issuer quote or live policy writes.
                        try:
                            with conn.transaction():
                                __import__('early_warning_spot_study').tick(
                                    conn,bundle,market,int(time.time()*1000))
                        except Exception as early_spot_exc:
                            print('BOB_EARLY_WARNING_SPOT_STUDY error='+
                                  type(early_spot_exc).__name__,flush=True)
                        try:
                            with conn.transaction():
                                __import__('intraday_timing_study').tick(
                                    conn,bundle,market,selection,quotes,int(time.time()*1000))
                        except Exception as timing_exc:
                            print('BOB_INTRADAY_TIMING error='+type(timing_exc).__name__,flush=True)
                        try:
                            with conn.transaction():
                                __import__('entry_opportunity_study').tick(conn,bundle,market,int(time.time()*1000))
                        except Exception as opportunity_exc:
                            print('BOB_ENTRY_OPPORTUNITY error='+type(opportunity_exc).__name__,flush=True)
                        # Independent original-spot study; never touches paper accounts,
                        # live Bob signals, ranking, broker endpoints or push routes.
                        try:
                            with conn.transaction():
                                __import__('rapid_leverage_study').tick(conn,bundle,int(time.time()*1000))
                        except Exception as rapid_exc:
                            print('BOB_RAPID_LEVERAGE error='+type(rapid_exc).__name__,flush=True)
                        # Two owner-requested separate 800/1000 EUR research
                        # accounts. This transaction is independent of the
                        # existing 15 ledgers and all broker/product routines.
                        try:
                            with family_trace.family('independent-intraday'), conn.transaction():
                                comparison = __import__('independent_intraday_paper').tick(
                                    conn,bundle,market,int(time.time()*1000))
                            if comparison and shadow_feed.enabled():
                                comparisons.append(("independent-intraday", comparison))
                        except Exception as independent_exc:
                            print('BOB_INDEPENDENT_INTRADAY error='+
                                  type(independent_exc).__name__,flush=True)
                        # Separate direction-confirmed counterfactual study. Never
                        # changes any account, product approval or real trade.
                        try:
                            with family_trace.family('confirmed-scenario'), conn.transaction():
                                comparison = __import__('confirmed_scenario_shadow').tick(
                                    conn,bundle,market,int(time.time()*1000))
                            if comparison and shadow_feed.enabled():
                                comparisons.append(("confirmed-scenario", comparison))
                        except Exception as scenario_exc:
                            print('BOB_CONFIRMED_SCENARIO_SHADOW error='+
                                  type(scenario_exc).__name__,flush=True)
                        # Independent bounded, original-minute Gold regime paper models.
                        # A study error never changes already committed EUR ledgers.
                        try:
                            with conn.transaction():
                                __import__('gold_short_scenarios').tick(
                                    conn,bundle,market,int(time.time()*1000))
                        except Exception as regime_exc:
                            print('BOB_SHORT_REGIME error='+type(regime_exc).__name__,
                                  flush=True)
                        # KO/issuer-quote cohorts only consume data already obtained
                        # by the original ranking and quote reader, no new API use.
                        try:
                            with conn.transaction():
                                __import__('gold_ko_distance_cohorts').tick(
                                    conn,market,selection,quotes,int(time.time()*1000))
                        except Exception as ko_study_exc:
                            print('BOB_KO_DISTANCE_STUDY error='+type(ko_study_exc).__name__,
                                  flush=True)
                        # New KO-backed paper arms compare balanced versus higher
                        # leverage only when stop/KO clearance and full-stake
                        # loss caps fit. Never mutate the existing KO cohorts.
                        try:
                            with conn.transaction():
                                __import__('gold_intraday_ko_leverage').tick(
                                    conn,market,selection,quotes,int(time.time()*1000))
                        except Exception as leverage_exc:
                            print('BOB_INTRADAY_KO_LEVERAGE error='+
                                  type(leverage_exc).__name__,flush=True)
                        print('BOB_PAPER checked profiles='+str(outcomes)+
                              ' direction='+str(market.get('direction'))+
                              ' ready='+str(market.get('ready'))+
                              ' priceFresh='+str(market.get('priceFresh')),flush=True)
                # The outer connection context has committed every included family.
                if comparisons:
                    shadow_feed.submit(comparisons, bundle, market)
            except Exception as exc:print('BOB_PAPER error='+type(exc).__name__,flush=True)
            finally:
                # Also runs after the paused-path continue, outside the DB
                # context. A failed commit never invalidates a valid snapshot.
                if feed_committed:
                    owner_product_evidence.invalidate()

def enqueue(bundle, db):
    # Avoid starting the quote/analysis worker because someone calls the API
    # during a scheduled weekend closure.
    if background_push.degiro_session() != 'trading':
        return
    global _latest,_study_latest,_thread,_bundle_generation
    with _guard:
        _latest=bundle
        previous_study_latest=_study_latest
        observed_now=time.time()*1000
        _study_enqueue_observations.append(observed_now)
        # Two hours at the configured 30-second cadence. If an even longer
        # interval elapses without a quality tick, the missing prefix leaves a
        # >90s edge from checkedAt and therefore still fails closed.
        del _study_enqueue_observations[:-240]
        _study_latest=newer_queued_paper_bundle(
            previous_study_latest,bundle,observed_now)
        _bundle_generation=next_quality_generation(
            previous_study_latest,_study_latest,_bundle_generation)
        rejection=rejected_newer_paper_bundle_evidence(
            previous_study_latest,bundle,observed_now)
        outcome=('selected' if _study_latest is bundle else
                 'rejected' if rejection is not None else 'retained')
        print_study_handoff_evidence(
            'BOB_STUDY_CANDIDATE_ENQUEUE',outcome,
            previous_study_latest,bundle,_study_latest,observed_now)
        if rejection is not None and _study_latest is previous_study_latest:
            print('BOB_STUDY_CANDIDATE_REJECTED '+
                  'reason='+rejection['reasonCode']+
                  ' current_source_at_ms='+str(rejection['currentSourceAt'])+
                  ' candidate_source_at_ms='+str(rejection['candidateSourceAt'])+
                  ' current_closed_15m_at_ms='+str(rejection['currentClosed15mAt'])+
                  ' candidate_closed_15m_at_ms='+str(rejection['candidateClosed15mAt']),
                  flush=True)
        _bundle_ready.set()
        if _thread is None or not _thread.is_alive():
            _thread=threading.Thread(target=_worker,args=(db,),daemon=True,name='bob-paper-simulation');_thread.start()



