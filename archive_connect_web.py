"""Owner-only upload and OAuth callback. No credentials in replies or URLs."""
import hashlib
import hmac
import html
import json
from urllib.parse import urlparse, urlencode
from urllib.request import Request, build_opener, HTTPSHandler
import bob_auth
import bob_oauth
from archive_connection import ORIGIN, CALLBACK

PATH = '/archive/connect'
SCRIPT = """document.getElementById('upload').addEventListener('submit',async e=>{e.preventDefault();const f=document.getElementById('file').files[0];const m=document.getElementById('message');if(!f||f.size>8192){m.textContent='Bitte eine JSON-Datei bis 8 KB auswählen.';return;}try{const config=JSON.parse(await f.text());const r=await fetch('/archive/connect/configure',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({csrf:document.getElementById('csrf').value,config})});if(!r.ok)throw Error();location.replace('/archive/connect');}catch(_){m.textContent='Datei konnte nicht gespeichert werden. Bitte Web-Client-JSON und Anmeldung prüfen.';}});"""


def binding(headers):
    cookie = bob_auth.cookie(headers, bob_auth.COOKIE)
    if not cookie:
        raise ValueError('Browser session required')
    return hashlib.sha256(cookie.encode()).hexdigest()


def csrf(headers):
    return hmac.new(bob_auth.STORE_TOKEN.encode(), ('archive-connect\0'+binding(headers)).encode(), hashlib.sha256).hexdigest()


def rpc(action, headers, **fields):
    base = bob_auth.STORE_URL.rstrip('/')
    if not base.startswith(('http://', 'https://')):
        base = 'http://' + base
    req = Request(base+'/archive-connection/'+action,
        data=json.dumps(dict(fields, binding=binding(headers))).encode(),
        headers={'Content-Type':'application/json', 'X-Bob-Push-Token':bob_auth.STORE_TOKEN}, method='POST')
    with build_opener(bob_auth.NoRedirect(), HTTPSHandler(context=bob_auth.verified_tls_context())).open(req, timeout=30) as response:
        raw = response.read(16385)
    if len(raw)>16384:
        raise ValueError('Invalid connection reply')
    return json.loads(raw)


def page(handler, body, *, referrer_policy="no-referrer"):
    data = bob_oauth.page('Bob mit Google Drive verbinden', body).encode()
    handler.send_response(200)
    for key, value in {'Content-Type':'text/html; charset=utf-8', 'Cache-Control':'no-store',
        'Referrer-Policy':referrer_policy, 'X-Frame-Options':'DENY', 'X-Content-Type-Options':'nosniff',
        'Content-Security-Policy':"default-src 'none'; script-src 'self'; connect-src 'self'; style-src 'unsafe-inline'; form-action 'self'; frame-ancestors 'none'; base-uri 'none'",
        'Content-Length':str(len(data))}.items():
        handler.send_header(key,value)
    handler.end_headers()
    handler.wfile.write(data)


def capacity_page(status):
    from datetime import datetime
    from zoneinfo import ZoneInfo

    def size(value):
        return f'{value / 10**9:.3f} GB' if type(value) is int and value >= 0 else 'unbekannt'

    def clock(value):
        try:
            stamp = datetime.fromisoformat(value)
            if stamp.tzinfo is not None:
                return stamp.astimezone(ZoneInfo('Europe/Zurich')).strftime('%d.%m.%Y %H:%M')
        except (TypeError, ValueError):
            pass
        return 'unbekannt'

    forecast = status.get('forecast') or {}
    states = {'observed': 'Messreihe vorhanden', 'insufficient': 'Messreihe zu kurz',
              'stale': 'Letzte Messung veraltet', 'no-net-growth': 'Kein Nettoverbrauch im Messfenster',
              'reserve-approaching': 'Warnung · Reserve innerhalb von sieben Tagen',
              'below-upload-headroom': 'Warnung · Platz für nächsten maximalen Upload fehlt'}
    trend = states.get(forecast.get('state'), 'Messung fehlt')
    days = forecast.get('daysToGuard')
    if type(days) is int:
        trend += f' · rund {days} Tage ab letztem Beleg bis zur Uploadgrenze'
    count = status.get('driveRequests')
    rows = [
        ('Drive frei vor dem letzten belegten Upload', size(forecast.get('availableBytes'))),
        ('Zeit des zugehörigen Belegs (Zürich)', clock(forecast.get('receiptAt'))),
        ('Entwicklung des Drive-Kontos', trend),
        ('Letzter Vergleich von Vollsicherungen', {
            'covered-backup-removed':'Ältere Vollkopie durch geprüfte Rekonstruktion ersetzt',
            'unique-history-retained':'Ältere Vollkopie für historische Daten erhalten',
            'no-storage-gain':'Kein Platzgewinn', 'historical-revisions-retained':'Drive-Versionen erhalten',
            'scratch-insufficient':'Temporärer Speicher knapp',
            'verification-incomplete':'Wiederherstellungsprüfung offen',
            'version-precondition-unavailable':'Versionsprüfung ausstehend',
            'proof-incomplete':'Sicherungsnachweis unvollständig',
            'drive-version-changed':'Dateiversion geändert'
        }.get(status.get('rotationState'), 'Noch kein Vergleich belegt')),
        ('Render-Volume belegt / gebucht', size(status.get('renderUsed')) + ' / ' + size(status.get('renderLimit'))),
        ('Aiven-Datenbank · logische Größe', size(status.get('aivenDatabase'))),
        ('Drive-HTTP-Aufrufe im letzten erfolgreichen Archivlauf', str(count) if type(count) is int else 'unbekannt'),
        ('Projektweiter API-Verbrauch und Tarif', 'Nachweis aus Google Cloud erforderlich'),
        ('Zusatzkosten der Archivierung', 'Ziel 0 CHF · tatsächlicher Rechnungsbetrag ungeprüft'),
        ('Künftige Workspace-API-Kosten', 'Standardstufe kostenlos innerhalb der Kontingente'),
        ('Letzter Archivversuch', {'verified': 'Erfolgreich', 'failed': 'Fehlgeschlagen',
             'running': 'Läuft', 'verified-existing-upload': 'Vorhandener Upload geprüft'}.get(status.get('attempt'), 'Unbekannt')),
        ('Letzte verifizierte Sicherung (Zürich)', clock(status.get('verifiedAt'))),
        ('Letzte zugehörige Wiederherstellung (Zürich)', clock(status.get('restoreAt')))]
    return '<h2>Archiv und Speicher</h2><dl>' + ''.join(
        '<dt>'+html.escape(label)+'</dt><dd>'+html.escape(value)+'</dd>' for label, value in rows
    ) + '</dl><p><a href="/archive/connect">Zur Archivverbindung</a></p>'


def route(handler, user, password):
    path = urlparse(handler.path).path
    if path != PATH and not path.startswith(PATH+'/'):
        return False
    try:
        if not user or not password or not bob_oauth.configured():
            bob_oauth.respond(handler,503,{'error':'unavailable'}); return True
        if handler.command == 'GET' and path == PATH+'/callback':
            # Bob's existing cookies stay SameSite=Strict. Google's cross-site
            # navigation receives no session; a user-activated same-origin link
            # resumes with the original cookie, then verifies binding and state.
            if len(handler.path)>8192:
                raise ValueError('Oversized callback')
            fields=bob_oauth.form_fields(urlparse(handler.path).query)
            if 'error' in fields:
                page(handler,'<p>Google-Freigabe abgebrochen.</p><a href="/archive/connect">Erneut starten</a>')
            else:
                destination=PATH+'/finish?'+urlencode({k:fields.get(k,'') for k in ('state','code')})
                page(handler,'<p>Bestätige die Rückkehr zu deiner angemeldeten Bob-Sitzung.</p><a rel="noreferrer" href="'+html.escape(destination,quote=True)+'">Verbindung in Bob abschließen</a>')
            return True
        if not bob_oauth.browser_ready(handler,user,password,return_view='archive-connect'):
            return True
        if handler.command == 'GET' and path == PATH+'/upload.js':
            data=SCRIPT.encode()
            handler.send_response(200)
            handler.send_header('Content-Type','application/javascript')
            handler.send_header('Cache-Control','no-store')
            handler.send_header('X-Content-Type-Options','nosniff')
            handler.send_header('Content-Length',str(len(data)))
            handler.end_headers(); handler.wfile.write(data)
        elif handler.command == 'GET' and path == PATH+'/storage':
            page(handler, capacity_page(rpc('storage', handler.headers)))
        elif handler.command == 'GET' and path == PATH:
            status=rpc('status',handler.headers)
            body='<p><a href="/archive/connect/storage">Archivstatus, Speicher und Kosten</a></p>'
            if status.get('connected'):
                body+='<p>Google-Freigabe gespeichert. Der aktuelle Archiv-Zugriff wird getrennt geprüft.</p>'
                if status.get('configured'):
                    # Refresh consent explicitly; keep the old credential until
                    # the owner completes the normal PKCE-bound Google flow.
                    body+='<p>Falls die Google-Berechtigung abgelaufen ist, kannst du sie hier selbst erneut freigeben. Bis zur Bestätigung bleibt die bestehende Verbindung gespeichert.</p><form method="post" action="/archive/connect/begin"><input type="hidden" name="csrf" value="'+csrf(handler.headers)+'"><button>Google-Zugriff erneut freigeben</button></form>'
            else:
                body+='<p>1. In deinem Google-Web-Client diese autorisierte Weiterleitungs-URI eintragen und speichern:</p><p style="overflow-wrap:anywhere">'+html.escape(CALLBACK)+'</p>'
                if not status.get('configured'):
                    body+='<p>2. Die heruntergeladene Web-Client-JSON direkt an Bob übertragen. Sie wird verschlüsselt gespeichert.</p><form id="upload"><input type="file" id="file" required><input type="hidden" id="csrf" value="'+csrf(handler.headers)+'"><button>Datei sicher speichern</button></form><p id="message" role="status"></p><script src="/archive/connect/upload.js" defer></script>'
                else:
                    body+='<p>Web-Client gespeichert. Google erlaubt Bob nur Zugriff auf mit dieser App erstellte oder ausdrücklich ausgewählte Dateien. Wähle dein Archiv-Konto.</p><form method="post" action="/archive/connect/begin"><input type="hidden" name="csrf" value="'+csrf(handler.headers)+'"><button>Bei Google freigeben</button></form>'
            # Same-origin form POST needs a non-null Origin; callback pages stay no-referrer.
            page(handler,body+'<p><a href="/">Zurück zu Bob</a></p>', referrer_policy='same-origin')
        elif handler.command == 'GET' and path == PATH+'/finish':
            if len(handler.path)>8192:
                raise ValueError('Oversized callback')
            fields=bob_oauth.form_fields(urlparse(handler.path).query)
            if 'error' in fields:
                page(handler,'<p>Google-Freigabe abgebrochen. Die Archivierung bleibt ausgeschaltet.</p><a href="/archive/connect">Erneut starten</a>')
            else:
                rpc('complete',handler.headers,state=fields.get('state',''),code=fields.get('code',''))
                bob_oauth.respond(handler,303,location=PATH)
        elif handler.command == 'POST' and path in (PATH+'/configure',PATH+'/begin'):
            if handler.headers.get('Origin') != ORIGIN:
                bob_oauth.respond(handler,403,{'error':'origin_required'}); return True
            fields=bob_oauth.read_body(handler,json_body=path.endswith('/configure'))
            if not isinstance(fields.get('csrf'),str) or not hmac.compare_digest(fields['csrf'],csrf(handler.headers)):
                bob_oauth.respond(handler,403,{'error':'invalid_csrf'}); return True
            if path.endswith('/configure'):
                rpc('configure',handler.headers,config=fields.get('config'))
                bob_oauth.respond(handler,200,{'configured':True})
            else:
                result=rpc('begin',handler.headers)
                url=result.get('url','')
                if not url.startswith('https://accounts.google.com/o/oauth2/v2/auth?'):
                    raise ValueError('Unexpected consent URL')
                page(handler,'<p>Öffne jetzt Google, um den Dateizugriff zu bestätigen.</p><a rel="noreferrer" href="'+html.escape(url,quote=True)+'">Weiter zu Google</a>')
        else:
            bob_oauth.respond(handler,404,{'error':'not_found'})
    except Exception:
        # Do not expose provider responses, uploaded secrets, codes or tokens.
        bob_oauth.respond(handler,400,{'error':'connection_failed_restart_from_archive_connect'})
    return True
