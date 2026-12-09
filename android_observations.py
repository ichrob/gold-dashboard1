"""Private app-screen observations, isolated from quotes, approvals and simulations."""
import handset_cloud
import hashlib
import json
import re
from datetime import datetime, timezone
from product_quotes import valid_isin

FIELDS = ('Geld','Brief','Zuletzt','Anzeigezeit','Hebel','KO-Schwelle','Basispreis','Bv','Handelsplatz','Tagesänderung (%)','Produktkopf')
REQUIRED = ('Geld','Brief','Anzeigezeit','Hebel','KO-Schwelle','Basispreis','Bv')
REQUESTABLE = REQUIRED + ('Währung',)
CODES = set('CONNECTION_ERROR LIST_TOP_RESULTS_MISSING LIST_TOP_RESULTS_OVERFLOW LIST_TOP_RESULTS_INCOMPLETE KEYBOARD_HIDE_FAILED LIST_IMAGES_DELIVERED LIST_FIRST_CAPTURED LIST_UPLOAD_FAILED LIST_SCROLL_UNAVAILABLE LIST_SCROLL_REJECTED LIST_SCROLL_NO_PROGRESS LIST_CAPTURE_FAILED LIST_CAPTURE_ANDROID_VERSION LIST_CAPTURE_SEARCH_MISSING LIST_CAPTURE_BOUNDS LIST_CAPTURE_WINDOW_CHANGED SEARCH_NO_PROGRESS SEARCH_TRANSITION_PENDING SEARCH_RETRY_PARENT COMPLETE PARTIAL READ_TIMEOUT SEARCH_MISSING SEARCH_TREE_EMPTY SEARCH_NOT_ACTIONABLE GOLD_IDENTITIES_MISSING SEARCH_AMBIGUOUS RESULT_MISSING NAVIGATION_REJECTED PROTECTED_VIEW PROTECTED_PASSWORD PROTECTED_LOGIN PROTECTED_ORDER PROTECTED_ORDER_CONFIRM PROTECTED_ORDER_TYPE PROTECTED_ORDER_PRICE PROTECTED_ORDER_QUANTITY PROTECTED_SENSITIVE_INPUT PROTECTED_SENSITIVE_CONTENT UNRECOGNIZED_INPUT INVALID_VIEW IDENTITY_CHANGED NO_QUOTES RETURN_FAILED SCROLL_LIMIT INVALID_QUOTES SEEK_LIMIT SCROLL_LAYOUT_CHANGED UNSAFE_VIEW USER_STOP STOPPED RUN_TIMEOUT USER_INTERRUPTED TRANSFER_ERROR STORAGE_ERROR SCREEN_LOCKED SERVICE_INTERRUPTED'.split())

# Fixed app navigation/stop events can accompany already captured observations.
# They never establish quote completeness or loosen draft validation.
# 10423+ intentionally records this fail-closed handoff when BACK/search cannot
# be verified. It is a diagnostic result, never a successful read or quote.
CODES.update("RETURN_NOT_CONFIRMED QUOTES_UNAVAILABLE".split())
CODES.update("RESULT_TAP_SENT RESULT_TAP_REJECTED LIST_RESTORE_NO_TARGET LIST_RESTORE_LIMIT LIST_RESTORE_REJECTED CATEGORY_NO_PROGRESS CATEGORY_AMBIGUOUS CATEGORY_RESULTS_PENDING CATEGORY_STRIP_AMBIGUOUS SESSION_EXPIRED SESSION_MISMATCH REMOTE_STOP SERVICE_STOPPED SERVICE_MISSING READ_ERROR".split())

# Fixed Bob one-tap start codes, with no credentials, exception text or screen data.
CODES.update("START_BUSY START_SERVICE_NOT_READY START_DIAGNOSTICS_UNPAIRED START_DEGIRO_MISSING START_PIN_TEST_MISSING START_PIN_UNAVAILABLE START_SESSION_FAILED START_LAUNCH_FAILED START_OTHER".split())

# Fixed preflight/handoff codes only: no exception or authentication contents.
CODES.update("ENTRY_START_BUSY ENTRY_START_SERVICE_UNAVAILABLE ENTRY_START_DIAGNOSTICS_UNPAIRED ENTRY_START_APP_UNAVAILABLE ENTRY_START_KEYPAD_UNVERIFIED ENTRY_START_DEVICE_LOCKED ENTRY_START_PIN_UNAVAILABLE ENTRY_START_LOGIN_FAILED ENTRY_START_SESSION_FAILED ENTRY_START_LAUNCH_FAILED LOGIN_HANDOFF_NO_ROOT LOGIN_HANDOFF_OTHER_APP LOGIN_HANDOFF_START_FAILED LOGIN_HANDOFF_DISABLED".split())

def _latest_runs_sql(limit):
    if limit not in (20,50): raise ValueError('Ungültiges Leselimit')
    return '''WITH latest_run_keys AS MATERIALIZED (
    SELECT batch_id,received_at FROM bob_android_read_runs
    ORDER BY received_at DESC,batch_id DESC LIMIT %d
)
SELECT runs.payload FROM latest_run_keys AS keys
JOIN bob_android_read_runs AS runs USING(batch_id)
ORDER BY keys.received_at DESC,keys.batch_id DESC''' % limit

_LATEST_RUNS_20_SQL = _latest_runs_sql(20)
_LATEST_RUNS_50_SQL = _latest_runs_sql(50)


def timestamp(value):
    if not isinstance(value,str) or len(value)>40: raise ValueError('Zeitangabe fehlt')
    at=datetime.fromisoformat(value.replace('Z','+00:00'))
    if at.tzinfo is None: raise ValueError('Zeitzone fehlt')
    return at


def parse_draft(raw, isin, now, requested_fields=None, *, owned_list=False):
    if not isinstance(raw,str) or len(raw)>8000: raise ValueError('Leseentwurf zu groß')
    lines=raw.splitlines()
    if not lines or lines[0]!='BOB APP-LESEENTWURF – NICHT VERIFIZIERT': raise ValueError('App-Entwurf fehlt')
    fixed={}; fields={}
    for line in lines[1:]:
        if line=='Kein automatischer Handelsnachweis, keine Freigabe, keine Order.': continue
        if line=='Produktwährung nicht nachgewiesen; nur ausdrücklich beschriftete Produktparameter, keine Kurse.':
            if 'unpriced' in fixed: raise ValueError('Doppelte Währungswarnung')
            fixed['unpriced']=True
            continue
        m=re.fullmatch(r'(ISIN|Quelle|Erfasst): (.+)',line)
        if m:
            if m[1] in fixed: raise ValueError('Doppelte Angabe')
            fixed[m[1]]=m[2];continue
        if line=="Kursstatus (Anzeige ungeprüft): Ansicht zeigt 'No data available'; kein beschriftetes Geld/Brief-Paar sichtbar":
            if 'Kursstatus' in fields: raise ValueError('Doppelter Kursstatus')
            fields['Kursstatus']=line.split(': ',1)[1]
            continue
        key, delimiter, value = line.rpartition(' (Anzeige ungeprüft): ')
        if (not delimiter or not 1 <= len(value) <= 60
                or key not in FIELDS+('Währung','Hinweis','Kursstatus')
                or key in fields): raise ValueError('Unbekanntes oder doppeltes Feld')
        fields[key]=value
    if fixed.get('ISIN')!=isin or fixed.get('Quelle')!='DEGIRO-App': raise ValueError('Produktkennung stimmt nicht')
    at=timestamp(fixed.get('Erfasst'))
    if at.year<2020 or (now-at).total_seconds() < -60: raise ValueError('Ungültige Erfassungszeit')
    unpriced = fixed.get('unpriced') is True
    has_quote = any(k in fields for k in ('Geld','Brief','Zuletzt'))
    requested_terms = (isinstance(requested_fields, list) and bool(requested_fields)
                       and set(requested_fields) <= {'Hebel','KO-Schwelle','Basispreis','Bv','Währung'}
                       and bool(set(requested_fields) & set(fields) & {'Hebel','KO-Schwelle','Basispreis','Bv'}))
    owned_terms = owned_list and not has_quote and bool(set(fields) & {'Hebel','KO-Schwelle','Basispreis','Bv','Tagesänderung (%)','Produktkopf'})
    if unpriced:
        # Only a precisely requested no-quote parameter observation may omit
        # currency. No quote, product-currency inference or market approval.
        if has_quote or not (requested_terms or owned_terms) or 'Währung' in fields:
            raise ValueError('Unbelegte Produktwährung')
    elif fields.get('Währung') not in ('EUR','CHF'):
        raise ValueError('Währung fehlt')
    if fields.get('Hinweis') not in ('Handel eingeschränkt','Kurse verzögert','Keine Aussage zur Handelbarkeit'): raise ValueError('Hinweis fehlt')
    for key in ('Geld','Brief','Zuletzt','Hebel','KO-Schwelle','Basispreis','Bv'):
        if key in fields and (not re.fullmatch(r'\d{1,9}(?:[,.]\d{1,4})?',fields[key]) or float(fields[key].replace(',','.'))<=0): raise ValueError('Ungültige Zahl')
    if not has_quote and not owned_terms:
        # No quotes are accepted only when a bounded, explicit missing-field
        # plan requests terms, and at least one requested term is visible.
        # Historical/independent app drafts still need an actual quote.
        terms={'Hebel','KO-Schwelle','Basispreis','Bv','Währung'}
        if (not isinstance(requested_fields,list) or not requested_fields or
                not set(requested_fields)<=terms or
                not set(requested_fields)&set(fields)&{'Hebel','KO-Schwelle','Basispreis','Bv'}):

            raise ValueError('Kurs fehlt')
    if 'Geld' in fields and 'Brief' in fields and float(fields['Geld'].replace(',','.'))>float(fields['Brief'].replace(',','.')): raise ValueError('Widersprüchliches Kurspaar')
    if 'Kursstatus' in fields and (fields['Kursstatus'] not in ('Geld/Brief nicht angezeigt',
            "Ansicht zeigt 'No data available'; kein beschriftetes Geld/Brief-Paar sichtbar") or
            'Geld' in fields or 'Brief' in fields):
        raise ValueError('Widersprüchlicher Kursstatus')
    if 'Produktkopf' in fields:
        number = r'[+−-]?\d{1,7}(?:[.,]\d{1,5})?'
        if not re.fullmatch(rf'(?:CHF|EUR|€) \d{{1,7}}[.,]\d{{1,5}} {number} \({number}%\)', fields['Produktkopf']):
            raise ValueError('Ungültige Produktkopfanzeige')
    if 'Tagesänderung (%)' in fields and not re.fullmatch(r'[+-]?\d{1,4}(?:[,.]\d{1,4})?', fields['Tagesänderung (%)']):
        raise ValueError('Ungültige Tagesänderung')
    if 'Anzeigezeit' in fields:
        datetime.strptime(fields['Anzeigezeit'],'%d/%m/%Y %H:%M')
    if 'Handelsplatz' in fields and not re.fullmatch(r'[\w ./-]{2,48}',fields['Handelsplatz']): raise ValueError('Handelsplatz ungültig')
    missing=[k for k in REQUIRED if k not in fields]
    return dict(isin=isin,observedAt=at.isoformat(),fields=fields,missingFields=missing,
                currencyVerified=not unpriced,
                verified=False,tradeApproved=False,executable=False,sourceTime=None,source='DEGIRO-App',raw=raw,staleAtReceipt=(now-at).total_seconds()>86400)


def validate_event_fields(run):
    """Check bounded handset event fields without loading product or image data."""
    if not isinstance(run, dict):
        raise ValueError('Leselauf fehlt')
    ids = run.get('isins')
    events = run.get('events')
    if not isinstance(ids, list) or not 1 <= len(ids) <= 12:
        raise ValueError('Ungültige Produktliste')
    if not isinstance(events, list) or len(events) > 48:
        raise ValueError('Leselauf unvollständig')
    for event in events:
        if (not isinstance(event, dict) or event.get('isin') not in ids
                or not isinstance(event.get('code'), str) or event['code'] not in CODES
                or type(event.get('attempt')) is not int or not 1 <= event['attempt'] <= 2):
            raise ValueError('Ungültiger Fehlereintrag')


def prepare(payload, feed, now=None, *, owned_list=False):
    now=now or datetime.now(timezone.utc)
    if not isinstance(payload,dict) or len(json.dumps(payload))>65536: raise ValueError('Leselauf zu groß')
    revision=payload.get('revision')
    if type(revision) is not int or not 1<=revision<=10000: raise ValueError('Ungültige Speicherversion')
    version=payload.get('appVersionCode')
    if version is not None and (type(version) is not int or not 1<=version<=2100000000): raise ValueError('Ungültige App-Version')
    batch=payload.get('batchId','');ids=payload.get('isins');rows=payload.get('results');events=payload.get('events')
    if not isinstance(batch,str) or not re.fullmatch('[a-f0-9]{32}',batch): raise ValueError('Leselauf-Kennung fehlt')
    if not isinstance(ids,list) or not 1<=len(ids)<=12 or any(not isinstance(i,str) or not valid_isin(i) for i in ids) or len(set(ids))!=len(ids): raise ValueError('Ungültige Produktliste')
    uploaded=timestamp(payload.get('listUploadedAt'))
    source=payload.get('listSource','bob-saved-list')
    if source not in ('bob-saved-list','degiro-gold-search'): raise ValueError('Ungültige Listenquelle')
    if uploaded.year<2020 or (now-uploaded).total_seconds() < -60: raise ValueError('Ungültiger Listenstand')
    if not isinstance(rows,list) or len(rows)>12 or not isinstance(events,list) or len(events)>48: raise ValueError('Leselauf unvollständig')
    requested = payload.get('requestedFields')
    if requested is not None:
        if not isinstance(requested,dict) or set(requested)!=set(ids): raise ValueError('Fehlfeldplan widerspricht Liste')
        for isin, fields in requested.items():
            if (not isinstance(fields,list) or not 1<=len(fields)<=len(REQUESTABLE) or
                    any(not isinstance(name,str) or name not in REQUESTABLE for name in fields) or
                    len(set(fields))!=len(fields)): raise ValueError('Ungültiger Fehlfeldplan')
    current={p.get('isin') for p in feed.get('products',[]) if isinstance(p,dict)}
    results=[];seen=set()
    for row in rows:
        if not isinstance(row,dict) or row.get('isin') not in ids or row['isin'] in seen: raise ValueError('Uneindeutige Zuordnung')
        seen.add(row['isin'])
        attempts=row.get('attempts')
        if type(attempts) is not int or not 1<=attempts<=2: raise ValueError('Versuchszahl ungültig')
        raw=row.get('draft','')
        required_fields=requested[row['isin']] if requested is not None else None
        observation=parse_draft(raw,row['isin'],now,required_fields,owned_list=owned_list) if raw else None
        if observation is not None and required_fields is not None:
            # Only the fields actually requested by Bob determine whether the
            # product's bounded follow-up is complete. The original screen
            # draft stays separate and UNVERIFIED; existing product sources
            # and quote timestamps are never overwritten by this import.
            observation['requestedFields']=required_fields
            observation['missingFields']=[name for name in required_fields
                                          if name not in observation['fields']]
        code=('PARTIAL' if observation['missingFields'] else 'COMPLETE') if observation else row.get('code')
        if observation and observation['missingFields'] and observation['fields'].get('Kursstatus') == 'Geld/Brief nicht angezeigt':
            code='QUOTES_UNAVAILABLE'
        if not isinstance(code,str) or code not in CODES or (not observation and code in ('COMPLETE','PARTIAL','QUOTES_UNAVAILABLE')): raise ValueError('Unbekannter oder unbelegter Lesestatus')
        results.append(dict(isin=row['isin'],code=code,attempts=attempts,observation=observation,
                            requestedFields=required_fields,
                            matchedCurrentList=row['isin'] in current))
    validate_event_fields(payload)
    safe_events=[]
    for e in events:
        at=timestamp(e.get('at'))
        if at.year<2020 or (now-at).total_seconds() < -60: raise ValueError('Protokollzeit ungültig')
        safe_events.append(dict(isin=e['isin'],code=e['code'],attempt=e['attempt'],at=at.isoformat()))
    return dict(batchId=batch,revision=revision,appVersionCode=version,listUploadedAt=uploaded.isoformat(),listSource=source,isins=ids,requestedFields=requested,results=results,events=safe_events,
                receivedAt=now.isoformat(),verified=False,tradeApproved=False,realOrders=False,
                scope='unverified-app-observations-not-market-inputs')



def research_summary(conn, list_uploaded_at, isins, now=None):
    """Read-only *display* of the latest matching handset run, never issuer evidence.

    The batch's own list timestamp follows the list-image upload by seconds.
    Bound that offset and require every requested ISIN to belong to the same
    screenshot universe; a previous batch must never bleed into a new list.
    """
    now = now or datetime.now(timezone.utc)
    try:
        list_time = timestamp(list_uploaded_at)
        universe = {v for v in isins if isinstance(v, str) and valid_isin(v)}
        if not universe: return {}
        rows = handset_cloud.resolve(conn.execute(_LATEST_RUNS_50_SQL).fetchall())
    except (ValueError, TypeError, AttributeError):
        return {}
    result = {}
    latest_receipts = {}
    for row in rows:
        run = row[0] if row else {}
        if not isinstance(run, dict) or run.get('listSource') != 'degiro-gold-search':
            continue
        try:
            when = timestamp(run.get('listUploadedAt'))
            received = timestamp(run.get('receivedAt'))
        except (ValueError, TypeError):
            continue
        binding=run.get('originalList')
        try:
            # Exact server-confirmed generation permits a later explicit read.
            # Legacy unbound runs retain the previous narrow time window.
            matches=(isinstance(binding,dict) and
                     isinstance(binding.get('batchId'),str) and
                     re.fullmatch('[a-f0-9]{32}',binding['batchId']) is not None and
                     timestamp(binding.get('uploadedAt'))==list_time) if binding is not None else (
                     0 <= (when-list_time).total_seconds() <= 900)
        except (ValueError,TypeError):
            matches=False
        if not (matches and
                0 <= (now-received).total_seconds() <= 86400 and
                set(run.get('isins', [])) <= universe and
                isinstance(run.get('results'), list)):
            continue
        for entry in run['results'][:10]:
            if not isinstance(entry, dict) or entry.get('isin') not in universe:
                continue
            isin = entry['isin']
            obs = entry.get('observation') or {}
            fields = obs.get('fields') if isinstance(obs, dict) else {}
            if not isinstance(fields, dict): fields = {}
            allowed = ('Geld','Brief','Zuletzt','Tagesänderung (%)','Produktkopf','Anzeigezeit','Hebel','KO-Schwelle',
                       'Basispreis','Bv','Währung','Handelsplatz','Hinweis')
            # Safe display-only subset from previously validated app observations.
            shown = {k: str(fields[k])[:60] for k in allowed
                     if isinstance(fields.get(k), str) and len(fields[k]) <= 60}
            # A failed refresh must remain visible even when we retain an older
            # useful observation. Receipt order is not a quote/source clock.
            receipt_key = (received, run.get('revision', 0))
            if isin not in latest_receipts or receipt_key > latest_receipts[isin][0]:
                latest_receipts[isin] = (receipt_key, {
                    'code': entry.get('code') if entry.get('code') in CODES else 'UNAVAILABLE',
                    'receivedAt': run.get('receivedAt'),
                    'hasObservation': bool(shown),
                })
            previous = result.get(isin)
            if previous:
                try:
                    if not shown or (previous.get('observedAt') and timestamp(previous['observedAt']) >= timestamp(obs.get('observedAt'))):
                        continue
                except (ValueError, TypeError):
                    continue
            from handset_import_assessment import extreme_display_spread_pct
            extreme_pct = extreme_display_spread_pct(shown)
            result[isin] = {
                'code': entry.get('code') if entry.get('code') in CODES else 'UNAVAILABLE',
                'fields': shown, 'observedAt': obs.get('observedAt') if shown else None,
                # Read-only derived warning; original, unverified price cells
                # and all independent issuer/market evidence remain unchanged.
                'quoteQuality': {'code': 'EXTREME_DISPLAY_SPREAD',
                                 'percentOfBid': extreme_pct,
                                 'knockoutVerified': False,
                                 'tradeApproved': False}
                                 if extreme_pct is not None else None,
                'requestedFields': [x for x in entry.get('requestedFields', []) if x in REQUESTABLE][:8]
                    if isinstance(entry.get('requestedFields'), list) else [],
                'missingFields': [x for x in obs.get('missingFields', []) if x in REQUESTABLE][:8]
                    if isinstance(obs.get('missingFields'), list) else [],
                'appVersionCode': run.get('appVersionCode'),
                'researchOnly': True, 'verified': False, 'tradeApproved': False,
                'sourceTime': None, 'executionConfirmed': False,
                'receivedAt': run.get('receivedAt'),
                'displayTimePrecision': 'minute' if shown.get('Anzeigezeit') else None,
                'displayTimezone': None,
                'clockNote': 'Anzeigezeit ohne bestätigte Zeitzone; Erfassung und Empfang sind getrennte Uhren.',
            }
    for isin, observation in result.items():
        observation['latestReadReceipt'] = latest_receipts[isin][1]
    return result


def init(conn):
    conn.execute('''CREATE TABLE IF NOT EXISTS bob_android_read_runs (
        batch_id TEXT PRIMARY KEY, received_at TIMESTAMPTZ NOT NULL DEFAULT now(), payload JSONB NOT NULL)''')
    conn.execute('CREATE INDEX IF NOT EXISTS bob_android_read_runs_time ON bob_android_read_runs(received_at DESC)')


def handle(conn,payload, *, original_list=None):
    if not isinstance(payload,dict): raise ValueError('Ungültige Anfrage')
    if payload.get('action') in ('plan-read','plan-save'):
        return __import__('handset_planning').handle(conn,payload)
    if payload.get('action')=='read':
        rows=handset_cloud.resolve(conn.execute(_LATEST_RUNS_20_SQL).fetchall())
        return dict(ok=True,runs=[r[0] for r in rows],verified=False,tradeApproved=False)
    if payload.get('action')!='save': raise ValueError('Unbekannte Aktion')
    run=payload.get('run')
    if not isinstance(run,dict): raise ValueError('Leselauf fehlt')
    batch=run.get('batchId');revision=run.get('revision')
    if not isinstance(batch,str) or not re.fullmatch('[a-f0-9]{32}',batch) or type(revision) is not int or not 1<=revision<=10000: raise ValueError('Leselauf-Kennung fehlt')
    key=f'{batch}:{revision}'
    digest=hashlib.sha256(json.dumps(run,sort_keys=True,separators=(',',':')).encode()).hexdigest()
    prior=conn.execute('SELECT payload FROM bob_android_read_runs WHERE batch_id=%s',(key,)).fetchone()
    if prior:
        if prior[0].get('transferHash')!=digest: raise ValueError('Speicherversion widerspricht gespeichertem Lauf')
        return dict(ok=True,saved=True,batchId=batch,revision=revision,duplicate=True,verified=False,tradeApproved=False)
    row=conn.execute('SELECT payload FROM bob_paper_products WHERE id=1').fetchone()
    result=prepare(run,row[0] if row else {},owned_list=original_list is not None)
    from handset_import_assessment import assess
    if original_list is not None:
        # Only the authenticated owned-list endpoint supplies this server-side
        # argument. Never copy a similarly named field from the device payload.
        if (not isinstance(original_list,dict) or set(original_list)!={'batchId','uploadedAt'}
                or not isinstance(original_list['batchId'],str)
                or not re.fullmatch('[a-f0-9]{32}',original_list['batchId'])):
            raise ValueError('Invalid original list binding')
        result['originalList']={'batchId':original_list['batchId'],
                                'uploadedAt':timestamp(original_list['uploadedAt']).isoformat()}
    result['importAssessment']=assess(result)
    result['transferHash']=digest
    conn.execute('''INSERT INTO bob_android_read_runs(batch_id,payload) VALUES(%s,%s::jsonb)
        ON CONFLICT(batch_id) DO NOTHING''',(key,json.dumps(handset_cloud.store_run(result))))
    stored=conn.execute('SELECT payload FROM bob_android_read_runs WHERE batch_id=%s',(key,)).fetchone()
    if not stored or stored[0].get('transferHash')!=digest: raise ValueError('Speicherung nicht bestätigt')
    return dict(ok=True,saved=True,batchId=batch,revision=revision,verified=False,tradeApproved=False)


def status(conn):
    """Bounded read-only AI/guardian diagnosis; no broker account data or raw text."""
    rows=handset_cloud.resolve(conn.execute(_LATEST_RUNS_50_SQL).fetchall())
    from handset_evidence_chain import project
    chain=project([row[0] for row in rows])
    runs=[]
    for row in rows[:5]:
        r=row[0]
        from handset_import_assessment import assess, VERSION
        stored_assessment=r.get('importAssessment')
        persisted=isinstance(stored_assessment,dict) and stored_assessment.get('version')==VERSION
        # Reproject older views from their original fields without changing the
        # historical receipt, assessment or stored product observations.
        assessment=stored_assessment if persisted else assess(r)
        runs.append(dict(batchId=r['batchId'],revision=r['revision'],receivedAt=r['receivedAt'],
            importAssessment=assessment, importAssessmentPersisted=persisted,
            appVersionCode=r.get('appVersionCode'),listUploadedAt=r['listUploadedAt'],listSource=r.get('listSource','bob-saved-list'),requested=len(r['isins']),
            results=[dict(isin=x['isin'],code=x['code'],attempts=x['attempts'],
                requestedFields=x.get('requestedFields'),
                missingFields=(x.get('observation') or {}).get('missingFields',list(REQUIRED)),
                matchedCurrentList=x['matchedCurrentList']) for x in r['results']],events=r['events'][-12:]))
    try:
        with conn.transaction():
            planning=__import__('handset_planning').read(conn)
    except Exception:
        planning=dict(status='unavailable',resultFresh=False)
    return dict(status='observed' if runs else 'not-observed',readOnly=True,runs=runs,evidenceChain=chain,planning=planning,
                scope='unverified-app-reader-results-not-trade-proof')
