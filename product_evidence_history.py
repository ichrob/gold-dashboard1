"""Owner-authenticated historical display evidence, isolated from trading inputs."""
import hashlib
import json
import math
import re
from datetime import datetime
from urllib.parse import urlsplit

SCHEMA = "bob-private-product-evidence-checkpoint/v1"
MAX_BYTES = 16_384
MAX_ROWS = 12
ISIN_RE = re.compile(r"^[A-Z]{2}[A-Z0-9]{9}[0-9]$")
PRODUCT_KEYS = {"isin", "issuer", "direction", "venueDisplayed", "currency",
                "underlying", "productTypeShown", "brokerScreenEvidence",
                "historicalPublicIssuerEvidence", "auditMissing", "tradeApproved"}
SCREEN_NUM = {"bid", "ask", "last", "open", "previousClose", "high", "low",
              "headerDisplayedPrice", "headerLeverage", "koDisplayed",
              "strikeDisplayed", "ratioDenominatorDisplayed"}
SCREEN_KEYS = SCREEN_NUM | {"source", "bidVolumeDisplayed", "askVolumeDisplayed",
                           "quoteDisplayTimeOriginal", "displayTimezone",
                           "termTimeOriginal", "chartAvailable", "agePolicy"}
ISSUER_KEYS = {"url", "source", "displayDateTimeOriginal", "bid", "ask",
               "leverageDisplayed", "koDisplayed", "strikeDisplayed", "ratio",
               "liveVerification", "notes"}
TOP_KEYS = {"schema", "purpose", "auditAt", "auditCounts", "researchOnly",
            "tradeApproved", "products", "safety"}
ISSUERS = {"Société Générale": {"Societe Generale OTC", "SOCIETE GENERALE OTC"},
           "BNP Paribas": {"BNP OTC", "BNP Paribas OTC"}}
ISSUER_DOMAINS = {"Société Générale": "www.sg-zertifikate.de",
                  "BNP Paribas": "derivate.bnpparibas.com"}


def check_keys(obj, allowed):
    if not isinstance(obj, dict) or not set(obj) <= allowed:
        raise ValueError("Unbekannte Nachweisfelder. Keine persönlichen Daten zulässig.")


def valid_isin(value):
    if not isinstance(value, str) or not ISIN_RE.fullmatch(value):
        return False
    expanded = "".join(str(ord(c)-55) if c.isalpha() else c for c in value)
    digits = [int(c) for c in reversed(expanded)]
    return sum(sum(divmod(d*(2 if i % 2 else 1), 10)) for i,d in enumerate(digits)) % 10 == 0


def num(value):
    if value is None:
        return None
    if type(value) not in (int, float) or not math.isfinite(value) or not 0 < value <= 1e9:
        raise ValueError("Ungültiger Produktwert.")
    return value


def date(value, fmt):
    if value is None:
        return None
    if not isinstance(value, str) or datetime.strptime(value, fmt).strftime(fmt) != value:
        raise ValueError("Ungültige Originalzeit.")
    return value


def check_pair(out):
    if out.get("bid") is not None and out.get("ask") is not None and out["bid"] > out["ask"]:
        raise ValueError("Geld-/Briefpaar widersprüchlich.")


def normalize(doc, feed):
    check_keys(doc, TOP_KEYS)
    serialized = json.dumps(doc, ensure_ascii=False, allow_nan=False)
    if len(serialized.encode("utf-8")) > MAX_BYTES:
        raise ValueError("Nachweisdatei zu groß.")
    if (doc.get("schema") != SCHEMA or doc.get("researchOnly") is not True
            or doc.get("tradeApproved") is not False):
        raise ValueError("Nur historische, nicht freigegebene Nachweise.")
    # Metadata is not authoritative and is never persisted; no account data,
    # arbitrary annotations or raw screenshot bytes leave this validator.
    safety = doc.get("safety", {})
    check_keys(safety, {"noAccountData","noTradingOrders","noDegiroChanges",
                       "importStatus","confirmedCurrentMarketStatus","doNotOverwriteNewerObservations"})
    if safety.get("confirmedCurrentMarketStatus") not in (None, False):
        raise ValueError("Kein aktueller Marktstatus zulässig.")
    products = doc.get("products")
    if not isinstance(products, list) or not 1 <= len(products) <= MAX_ROWS:
        raise ValueError("Ungültige Nachweisanzahl.")
    if (not isinstance(feed,dict) or feed.get("listOrigin") != "degiro-screenshot"
            or not feed.get("listUploadedAt")):
        raise ValueError("Aktive DEGIRO-Liste nicht nachgewiesen.")
    listed = {p.get("isin"):p for p in feed.get("products", []) if isinstance(p, dict)}
    rows = []
    seen = set()
    for p in products:
        check_keys(p, PRODUCT_KEYS)
        isin, issuer, venue, ccy = (p.get(k) for k in ("isin","issuer","venueDisplayed","currency"))
        if (not valid_isin(isin) or isin not in listed or isin in seen
                or issuer not in ISSUERS or venue not in ISSUERS[issuer]
                or ccy not in ("EUR","CHF") or p.get("direction") not in ("LONG","SHORT")
                or p.get("tradeApproved") is not False or p.get("underlying") != "Gold"):
            raise ValueError("Produktidentität oder aktueller Listenkontext nicht bestätigt.")
        if listed[isin].get("direction") in ("LONG","SHORT") and listed[isin]["direction"] != p["direction"]:
            raise ValueError("Produktrichtung widerspricht Liste.")
        seen.add(isin)
        s = p.get("brokerScreenEvidence")
        check_keys(s, SCREEN_KEYS)
        if (s.get("source") != "Vom Nutzer bereitgestellte DEGIRO-Produktbilder"
                or s.get("displayTimezone") is not None or s.get("termTimeOriginal") is not None):
            raise ValueError("Unbestätigte Quellzeit darf nicht ergänzt werden.")
        screen = {k: num(s.get(k)) for k in SCREEN_NUM if k in s}
        screen["quoteDisplayTimeOriginal"] = date(s.get("quoteDisplayTimeOriginal"), "%d/%m/%Y %H:%M")
        screen["displayTimezone"] = None
        screen["termTimeOriginal"] = None
        check_pair(screen)
        if not any(screen.get(k) is not None for k in SCREEN_NUM):
            raise ValueError("Keine Produktbeobachtung enthalten.")
        for k in ("bidVolumeDisplayed","askVolumeDisplayed"):
            if k in s:
                if not isinstance(s[k], str) or not re.fullmatch(r"\d{1,9}(?:[.,]\d{1,3})?[KM]?", s[k]):
                    raise ValueError("Ungültiges Anzeigevolumen.")
                screen[k] = s[k]
        if "chartAvailable" in s:
            if type(s["chartAvailable"]) is not bool:
                raise ValueError("Ungültiger Chartstatus.")
            screen["chartAvailable"] = s["chartAvailable"]
        row = {"isin":isin,"issuer":issuer,"direction":p["direction"],"venueDisplayed":venue,
               "currency":ccy,"underlying":"Gold","brokerScreenEvidence":screen,
               "sourceKind":"user-supplied-product-screenshot",
               "historyOnly":True,"verified":False,"tradeApproved":False,
               "executionConfirmed":False,"currentMarketStatusConfirmed":False}
        kind = p.get("productTypeShown")
        if kind is not None:
            if kind not in ("Turbo BEST Open-End Put","Turbo BEST Open-End Call",
                            "Unlimited Short","Unlimited Long"):
                raise ValueError("Unbekannter Produktkopf.")
            row["productTypeShown"] = kind
        e = p.get("historicalPublicIssuerEvidence")
        if e is not None:
            check_keys(e, ISSUER_KEYS)
            if (e.get("liveVerification") is not False or
                    e.get("source") != "Suchindex-Auszug der Originalproduktseite"):
                raise ValueError("Kein aktueller Emittentennachweis zulässig.")
            u = urlsplit(e.get("url", ""))
            if (u.scheme != "https" or u.netloc != ISSUER_DOMAINS[issuer]
                    or u.query or u.fragment or u.path.rstrip("/").split("/")[-1].upper() != isin):
                raise ValueError("Emittentenlink stimmt nicht mit Produkt überein.")
            ee = {k:num(e.get(k)) for k in ("bid","ask","leverageDisplayed","koDisplayed","strikeDisplayed","ratio")}
            check_pair(ee)
            ee.update(url=e["url"], displayDateTimeOriginal=date(e.get("displayDateTimeOriginal"), "%d.%m.%Y %H:%M:%S"),
                      sourceKind="historical-index-excerpt", liveVerification=False)
            row["historicalPublicIssuerEvidence"] = ee
        rows.append(row)
    result = {"schema":"bob-product-evidence-history/v1","historyOnly":True,
              "tradeApproved":False,"products":sorted(rows,key=lambda r:r["isin"])}
    raw = json.dumps(result, sort_keys=True, ensure_ascii=False, separators=(",",":"))
    return hashlib.sha256(raw.encode("utf-8")).hexdigest(), result


def init(conn):
    conn.execute("""CREATE TABLE IF NOT EXISTS bob_product_evidence_history_v1 (
        digest TEXT PRIMARY KEY, received_at TIMESTAMPTZ NOT NULL DEFAULT now(),
        payload JSONB NOT NULL)""")


def handle(conn, request):
    check_keys(request, {"action","document","digest"})
    action = request.get("action")
    if action == "read":
        digest = request.get("digest")
        if not isinstance(digest,str) or not re.fullmatch(r"[a-f0-9]{64}",digest):
            raise ValueError("Belegkennung fehlt.")
        stored = conn.execute("SELECT payload FROM bob_product_evidence_history_v1 WHERE digest=%s",(digest,)).fetchone()
        return {"ok": True,"found":bool(stored),"digest":digest,"record":stored[0] if stored else None}
    if action != "save":
        raise ValueError("Unbekannte Aktion.")
    feed = conn.execute("SELECT payload FROM bob_paper_products WHERE id=1 FOR SHARE").fetchone()
    digest, record = normalize(request.get("document"), feed[0] if feed else {})
    conn.execute("""INSERT INTO bob_product_evidence_history_v1(digest,payload)
        VALUES(%s,%s::jsonb) ON CONFLICT(digest) DO NOTHING""",
        (digest,json.dumps(record,ensure_ascii=False)))
    stored = conn.execute("SELECT payload FROM bob_product_evidence_history_v1 WHERE digest=%s",(digest,)).fetchone()
    if not stored or stored[0] != record:
        raise RuntimeError("Persistenzprüfung fehlgeschlagen.")
    return {"ok":True,"saved":True,"digest":digest,"products":len(record["products"]),
            "historyOnly":True,"tradeApproved":False}


PAGE = """<!doctype html><html lang="de"><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Bob – historische Produktnachweise</title>
<style>body{font:16px system-ui;max-width:42rem;margin:2rem auto;padding:0 1rem}button,input{font:inherit;margin:.5rem 0}pre{white-space:pre-wrap;overflow-wrap:anywhere;background:#eee;padding:1rem}</style>
<h1>Historische Produktnachweise</h1>
<p>Dieser Import speichert ausschliesslich historische Belege. Er ändert weder Live-Kurse noch die Produktfreigabe oder DEGIRO-Einlesung.</p>
<label for="proof">Private Produktnachweis-Datei (JSON)</label><br>
<input id="proof" type="file" accept="application/json,.json"><br>
<button id="save" disabled>Geprüfte Datei speichern</button>
<p id="preview" role="status"></p>
<label for="digest">Belegkennung zum Rücklesen</label><br>
<input id="digest" type="text" maxlength="64" autocomplete="off"><br>
<button id="read">Gespeicherten Beleg lesen</button>
<pre id="result" role="status"></pre>
<script src="/produktnachweise.js"></script></html>"""
SCRIPT = """'use strict';
const q=id=>document.getElementById(id), file=q('proof'), save=q('save'), read=q('read');
let doc=null,busy=false;
const status=x=>q('result').textContent=x;
file.addEventListener('change',async()=>{
  doc=null;save.disabled=true;q('preview').textContent='';
  try{
    const f=file.files[0];if(!f||f.size>16384)throw Error('Datei fehlt oder ist zu gross.');
    const x=JSON.parse(await f.text());
    if(x.schema!=='bob-private-product-evidence-checkpoint/v1'||x.researchOnly!==true||x.tradeApproved!==false||!Array.isArray(x.products)||!x.products.length||x.products.length>12)throw Error('Kein passender Nachweis.');
    doc=x;q('preview').textContent=x.products.length+' historische Produktnachweise bereit. Keine Handelsfreigabe.';save.disabled=false;
  }catch(e){status('Datei nicht übernommen.');}
});
async function post(body){
  const res=await fetch('/api/product-evidence-history',{method:'POST',credentials:'same-origin',headers:{'Content-Type':'application/json'},body:JSON.stringify(body),signal:AbortSignal.timeout(15000)});
  if(!res.ok)throw Error('Bob verweigert den Import oder ist nicht erreichbar.');
  return await res.json();
}
save.addEventListener('click',async()=>{
  if(!doc||busy)return;busy=true;save.disabled=true;
  try{
    const r=await post({action:'save',document:doc});
    if(r.ok!==true||r.saved!==true||r.tradeApproved!==false||r.historyOnly!==true)throw Error('Kein Speichernachweis.');
    q('digest').value=r.digest;
    const b=await post({action:'read',digest:r.digest});
    if(b.found!==true||b.digest!==r.digest||b.record?.historyOnly!==true||b.record?.tradeApproved!==false)throw Error('Rücklesen nicht bestätigt.');
    status('Gespeichert und rückgelesen: '+r.products+' historische Belege. Keine Handelsfreigabe.');
  }catch(e){status('Abnahme offen: '+e.message+' Keine automatische Wiederholung.');}
  finally{busy=false;save.disabled=!doc;}
});
read.addEventListener('click',async()=>{
  if(busy)return;busy=true;
  try{
    const r=await post({action:'read',digest:q('digest').value.trim()});
    status(r.found===true?JSON.stringify(r.record,null,2):'Kein Beleg mit dieser Kennung.');
  }catch(e){status(e.message);}finally{busy=false;}
});"""


def serve(handler, path):
    if path not in ("/produktnachweise","/produktnachweise.js"):
        return False
    import bob_auth
    if not handler.authenticated():
        bob_auth.send(handler,303,location="/login?view=product-evidence-history")
        return True
    body = (PAGE if path == "/produktnachweise" else SCRIPT).encode("utf-8")
    handler.send_response(200)
    handler.send_header("Content-Type","text/html; charset=utf-8" if path == "/produktnachweise" else "text/javascript; charset=utf-8")
    handler.send_header("Content-Security-Policy","default-src 'none'; script-src 'self'; style-src 'unsafe-inline'; connect-src 'self'; frame-ancestors 'none'; base-uri 'none'; form-action 'none'")
    handler.send_header("Cache-Control","no-store")
    handler.send_header("X-Content-Type-Options","nosniff")
    handler.send_header("X-Frame-Options","DENY")
    handler.send_header("Referrer-Policy","no-referrer")
    handler.send_header("Content-Length",str(len(body)))
    handler.end_headers()
    handler.wfile.write(body)
    return True
