"""Secure, read-only DEGIRO email-import staging.

A received email is NOT a broker execution proof or an executable order.
Everything remains pending user review; no active trades are created.
"""
import base64
import hashlib
import hmac
import json
import math
import os
import re
import time
from datetime import datetime, timezone
from email.utils import parseaddr
from html.parser import HTMLParser
from zoneinfo import ZoneInfo

VERSION = "degiro-email-staging-v1"
MAX_BODY = 128 * 1024
ZURICH = ZoneInfo("Europe/Zurich")
ISIN_RE = re.compile(r"(?<![A-Z0-9])[A-Z]{2}[A-Z0-9]{9}[0-9](?![A-Z0-9])")
NUMBER = r"([0-9]+(?:[.'\u2019 ][0-9]{3})*(?:[,\.][0-9]{1,6})?)"


def verify_svix(body, headers, secret, now=None):
    """Verify AgentMail's Svix signature over ORIGINAL bytes, not parsed JSON."""
    if not isinstance(body, bytes) or not 0 < len(body) <= MAX_BODY:
        raise ValueError("invalid webhook size")
    if not secret or not secret.startswith("whsec_"):
        raise ValueError("webhook not configured")
    msg_id = headers.get("svix-id") or headers.get("webhook-id")
    when = headers.get("svix-timestamp") or headers.get("webhook-timestamp")
    sig = headers.get("svix-signature") or headers.get("webhook-signature")
    if not all(isinstance(x, str) and x for x in (msg_id, when, sig)):
        raise ValueError("missing signature")
    if len(msg_id) > 160 or len(sig) > 2048 or not when.isdecimal():
        raise ValueError("malformed signature")
    now = time.time() if now is None else now
    if abs(now - int(when)) > 300:
        raise ValueError("webhook timestamp expired")
    try:
        key = base64.b64decode(secret[6:] + "=" * (-len(secret[6:]) % 4), validate=True)
    except (ValueError, base64.binascii.Error):
        raise ValueError("invalid secret") from None
    if len(key) < 16:
        raise ValueError("invalid secret")
    expected = base64.b64encode(hmac.new(
        key, msg_id.encode() + b"." + when.encode() + b"." + body,
        hashlib.sha256).digest()).decode()
    signatures = [x[3:] for x in sig.split() if x.startswith("v1,")]
    if not signatures or not any(hmac.compare_digest(x, expected) for x in signatures):
        raise ValueError("webhook signature invalid")
    payload = json.loads(body)
    if not isinstance(payload, dict):
        raise ValueError("invalid webhook payload")
    return payload, msg_id


def isin_ok(value):
    if not isinstance(value, str) or not ISIN_RE.fullmatch(value):
        return False
    digits = "".join(str(ord(c) - 55) if c.isalpha() else c for c in value)
    acc = 0
    for idx, char in enumerate(reversed(digits)):
        n = int(char) * (2 if idx % 2 else 1)
        acc += n // 10 + n % 10
    return acc % 10 == 0


def number(raw):
    if not isinstance(raw, str):
        return None
    s = raw.strip().replace(" ", "").replace("'", "").replace("\u2019", "")
    if "," in s:
        if s.count(",") != 1:
            return None
        s = s.replace(".", "").replace(",", ".")
    elif s.count(".") > 1:
        s = s.replace(".", "")
    try:
        v = float(s)
        return v if math.isfinite(v) and v > 0 else None
    except (ValueError, OverflowError):
        return None


def labelled_value(text, labels):
    # A line prefix cannot rescan subsequent blank lines. Each whitespace run
    # has one owner; separators/currency delimit the optional following runs.
    # Look ahead without consuming a following line's whitespace: every
    # labelled value counts, including an adjacent or indented duplicate.
    # Multiple values deliberately remain incomplete, never first-value wins.
    matches = re.findall(r"(?=(?:^|\n)[^\S\n]*(?:" + labels + r")\s*(?:[:=\-]\s*)?(?:(?:EUR|€)\s*)?" + NUMBER + r"\s*(?:€|EUR|Stk\.?|Stück)?\b)", text, re.I)
    return matches[0] if len(matches) == 1 else None


def price_value(text):
    # One explicit fill price is mandatory; a market quote is not an execution.
    raw = labelled_value(text, r"Ausführungskurs|Ausführungspreis|Kaufkurs|Verkaufskurs|Executed Price|Execution Price|Fill Price")
    return number(raw) if raw else None


def execution_time(text):
    raw = re.findall(
        r"(?:^|\n)[^\S\n]*(?:Ausführungsdatum|Ausführungszeit|Handelszeit|Execution time|Executed at)\s*(?:[:=\-]\s*)?([^\n]{10,60})",
        text, re.I)
    if len(raw) != 1:
        return None
    value = raw[0].strip()
    dt = None
    try:
        dt = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        match = re.fullmatch(
            r"(\d\d)[./](\d\d)[./](\d{4})\s+(\d\d):(\d\d)(?::(\d\d))?\s*(CET|CEST|UTC|Z|[+-]\d\d:\d\d)?",
            value, re.I)
        if match:
            day, month, year, hour, minute, seconds, tzname = match.groups()
            # An undated timezone or missing seconds cannot prove a 90-second quote.
            if not tzname:
                return None
            from datetime import timedelta
            tz = {"CET":timezone(timedelta(hours=1)),
                  "CEST":timezone(timedelta(hours=2)),
                  "UTC":timezone.utc, "Z":timezone.utc}.get(tzname.upper())
            if tz is None:
                sign = 1 if tzname[0] == "+" else -1
                tz = timezone(sign * timedelta(hours=int(tzname[1:3]), minutes=int(tzname[4:6])))
            try:
                dt = datetime(int(year), int(month), int(day),
                              int(hour), int(minute), int(seconds or 0), tzinfo=tz)
            except ValueError:
                return None
    if dt is None or dt.tzinfo is None:
        return None
    return dt.astimezone(timezone.utc).isoformat()


def parse_confirmation(subject, text):
    """Only structured, unambiguous, post-trade executions become proposals.

    Never infer execution from a pre-trade order, security name or total.
    A screenshot/PDF-only confirmation is left incomplete, not guessed.
    """
    if not isinstance(subject, str) or not isinstance(text, str):
        return {"status":"incomplete", "reason":"Mailtext fehlt"}
    # The real DEGIRO transaction PDF and some notification mail bodies use
    # table labels "Auftrag" and "Kurs", not "Transaktion"/"Ausführungskurs".
    # Use a dedicated fail-closed parser, never turn its historical clock into
    # a UTC market timestamp, and never activate positions from email alone.
    if "Die folgende Order wurde ausgeführt" in text and "Auftrag" in text:
        import trade_document_import
        return trade_document_import.parse_document_text(text)
    if len(text) > MAX_BODY:
        return {"status":"incomplete", "reason":"Mail zu groß"}
    if not re.search(r"\bDEGIRO\b", subject + "\n" + text, re.I):
        return {"status":"ignored", "reason":"Keine DEGIRO-Bestätigung"}
    # Ignore unsolicited account messages, transactions, deposits etc.
    if not re.search(r"\b(Ausführung|ausgeführt|executed|execution|fill|trade confirmation)\b", subject + "\n" + text, re.I):
        return {"status":"incomplete", "reason":"Ausführung nicht eindeutig bestätigt"}
    if re.search(r"\b(storniert|cancelled|abgelehnt|rejected|ausstehend|pending)\b", subject + "\n" + text, re.I):
        return {"status":"incomplete", "reason":"Order ist nicht eindeutig ausgeführt"}
    ids = set(ISIN_RE.findall(text.upper()))
    if len(ids) != 1 or not isin_ok(next(iter(ids))):
        return {"status":"incomplete", "reason":"ISIN fehlt, mehrfach oder ungültig"}
    # Require an explicitly labelled transaction side, not a product's Long/Short.
    direction = re.findall(r"(?:^|\n)[^\S\n]*(?:Transaktion|Ordertyp|Geschäft|Order action|Transaction)\s*(?:[:=\-]\s*)?(Kauf|Verkauf|Buy|Sell)\b", text, re.I)
    if len(direction) != 1:
        return {"status":"incomplete", "reason":"Kauf/Verkauf unklar"}
    side = "BUY" if direction[0].lower() in ("kauf", "buy") else "SELL"
    count_raw = labelled_value(text, r"Anzahl|Stückzahl|Quantity|Executed Quantity")
    qty = number(count_raw) if count_raw else None
    price = price_value(text)
    timestamp = execution_time(text)
    currency_check = bool(re.search(r"(?:^|\n)[^\S\n]*(?:Währung|Currency)\s*(?:[:=\-]\s*)?(EUR|€)\b", text, re.I)
                          or re.search(r"(?:(?:Ausführungskurs|Ausführungspreis|Kaufkurs|Verkaufskurs|Execution Price|Fill Price)[^\n]{0,40})\bEUR\b", text, re.I))
    if qty is None or not qty.is_integer() or not 0 < qty <= 1000000 or price is None or not timestamp or not currency_check:
        return {"status":"incomplete", "reason":"Stückzahl, EUR-Ausführungskurs oder Kurszeit nicht sicher belegt",
                "isin":next(iter(ids)), "side":side}
    return {"status":"pending-review", "reason":"E-Mail erkannt; Broker-Ausführung nicht unabhängig verifiziert",
            "isin":next(iter(ids)), "side":side, "quantity":int(qty),
            "priceEur":price, "executedAt":timestamp}


def confirmation_html_text(raw):
    """Read table text locally, without executing HTML or loading resources."""
    if not isinstance(raw, str) or len(raw) > MAX_BODY:
        return ""

    class TextReader(HTMLParser):
        def __init__(self):
            super().__init__(convert_charrefs=True)
            self.parts = []
            self.skip = 0

        def handle_starttag(self, tag, attrs):
            if tag in ("script", "style"):
                self.skip += 1
            if not self.skip and tag in ("td", "th", "tr", "p", "div", "br"):
                self.parts.append("\n")

        def handle_endtag(self, tag):
            if tag in ("script", "style"):
                self.skip = max(0, self.skip - 1)
            if not self.skip and tag in ("td", "th", "tr", "p", "div"):
                self.parts.append("\n")

        def handle_data(self, data):
            if not self.skip:
                self.parts.append(re.sub(r"\s+", " ", data))

    reader = TextReader()
    reader.feed(raw)
    return "\n".join(line.strip() for line in "".join(reader.parts).splitlines() if line.strip())


def import_event(event, allowed_sender):
    if event.get("type", "event") != "event" or event.get("event_type") != "message.received":
        return {"status":"ignored", "reason":"Kein eingegangener E-Mail-Event"}
    message = event.get("message")
    if not isinstance(message, dict):
        raise ValueError("message missing")
    raw_from = message.get("from_") or message.get("from") or ""
    if isinstance(raw_from, list):
        if len(raw_from) != 1 or not isinstance(raw_from[0], str):
            return {"status":"sender-unconfirmed", "reason":"Absender mehrdeutig"}
        raw_from = raw_from[0]
    if not isinstance(raw_from, str):
        return {"status":"sender-unconfirmed", "reason":"Absender nicht lesbar"}
    sender = parseaddr(raw_from)[1].lower()
    recipients = message.get("to") or []
    if isinstance(recipients, str):
        recipients = [recipients]
    # AgentMail's signed inbox_id identifies delivery. Redirected mail retains
    # the original To header; that header does not identify the receiving inbox.
    # A contradictory inbox must never be rescued by a matching To header.
    inbox = message.get("inbox_id")
    if inbox is not None and inbox != "bob-degiro@agentmail.to":
        return {"status":"ignored", "reason":"Anderes AgentMail-Postfach"}
    if (inbox is None and (not isinstance(recipients, list) or
            not recipients or any(not isinstance(x, str) for x in recipients) or
            not any(parseaddr(x)[1].lower() == "bob-degiro@agentmail.to"
                    for x in recipients))):
        return {"status":"ignored", "reason":"Andere Empfängeradresse"}
    allowed = parseaddr(allowed_sender or "")[1].lower()
    # A sender address is not DKIM proof. Do not activate trades from it.
    permitted_forward = bool(sender and allowed and hmac.compare_digest(sender, allowed))
    # Original DEGIRO confirmations retain notifications@degiro.com as From when
    # the user's mailbox redirects them unchanged into the signed AgentMail inbox.
    # Permit PARSING/STAGING only, never establish sender authentication or submit
    # any broker action from the address/header alone.
    original_degiro = (inbox == "bob-degiro@agentmail.to"
                       and sender == "notifications@degiro.com"
                       and re.match(r"^DEGIRO\s*-\s*Transaktionsbestätigung\s*:", message.get("subject") or "", re.I))
    if not (permitted_forward or original_degiro):
        return {"status":"sender-unconfirmed", "reason":"Weiterleitungs-/Originalabsender nicht zugeordnet"}
    body = message.get("text") or message.get("extracted_text") or ""
    if not isinstance(body, str):
        body = ""
    # GMX Android forwards can be HTML-only. The extracted reply omits the
    # quoted broker confirmation, so use the full HTML when text is absent.
    html_source = not body.strip() and isinstance(message.get("html"), str)
    if html_source:
        body = confirmation_html_text(message["html"])
    result = parse_confirmation(message.get("subject",""), body)
    if html_source and result.get("status") == "pending-review":
        result["sourceKind"] = "DEGIRO-execution-email-HTML"
        result["reason"] = "DEGIRO-HTML-Bestätigung erkannt; Prüfung der Ausführung und Zeitzone erforderlich"
    if result.get("status") == "pending-review":
        result["senderKind"] = "original-degiro-unverified" if original_degiro else "configured-forwarder"
        if original_degiro:
            result["reason"] = "Originalabsender im privaten Postfach erkannt; echte Absenderauthentifizierung nicht unabhängig bestätigt"
    return result


def init(conn):
    conn.execute("""CREATE TABLE IF NOT EXISTS bob_trade_email_import (
       message_id TEXT PRIMARY KEY,
       imported_at TIMESTAMPTZ NOT NULL DEFAULT now(),
       payload JSONB NOT NULL
    )""")


def receive(conn, event, signed_id, allowed_sender):
    result = import_event(event, allowed_sender)
    message = event.get("message") or {}
    if not isinstance(message, dict):
        message = {}
    msg_id = message.get("message_id")
    # Stable delivery id for retries; do not store raw financial emails.
    if not isinstance(msg_id, str) or not 1 <= len(msg_id) <= 200:
        msg_id = signed_id
    if not isinstance(msg_id, str) or len(msg_id) > 200:
        raise ValueError("invalid message id")
    record = dict(messageId=msg_id, version=VERSION, result=result, receivedAt=datetime.now(timezone.utc).isoformat())
    inserted = conn.execute("""INSERT INTO bob_trade_email_import(message_id,payload)
          VALUES(%s,%s::jsonb) ON CONFLICT DO NOTHING RETURNING message_id""",
          (msg_id,json.dumps(record))).fetchone()
    # Return no confidential data to the webhook caller.
    return {"ok":True, "new":bool(inserted)}


def report(conn):
    rows=conn.execute("""SELECT payload || jsonb_build_object('messageId',message_id) FROM bob_trade_email_import
       ORDER BY imported_at DESC LIMIT 30""").fetchall()
    return {"ok":True, "configured":bool(os.environ.get("BOB_AGENTMAIL_WEBHOOK_SECRET") and
                                     os.environ.get("BOB_EMAIL_ALLOWED_FROM")),
            "items":[r[0] for r in rows], "mode":"read-only-pending-review",
            "notice":"Keine Brokerorders. E-Mail-Daten sind noch kein bestätigter Trade."}


def receipt_enrichment(previous, incoming):
    """Permit missing CHF evidence only for the identical recorded execution."""
    if not isinstance(previous, dict) or not isinstance(incoming, dict):
        return False
    # Old redirect handling ignored an original broker receipt when its To
    # header named the owner rather than the receiving AgentMail inbox. Only
    # a newly parsed original in the authenticated inbox can repair that case.
    if (previous.get('status') == 'ignored'
            and previous.get('reason') == 'Andere Empfängeradresse'
            and incoming.get('status') == 'pending-review'):
        return (incoming.get('senderKind') == 'original-degiro-unverified'
                and incoming.get('sourceKind') == 'DEGIRO-execution-email-HTML'
                and isin_ok(incoming.get('isin'))
                and incoming.get('side') in ('BUY', 'SELL')
                and type(incoming.get('quantity')) is int and incoming['quantity'] > 0
                and type(incoming.get('priceEur')) in (int, float)
                and math.isfinite(incoming['priceEur']) and incoming['priceEur'] > 0
                and bool(re.fullmatch(r'[a-f0-9]{64}', incoming.get('orderIdDigest') or ''))
                and bool(incoming.get('executedLocal')))
    if previous.get('status') != 'pending-review' or incoming.get('status') != 'pending-review':
        return False
    if previous.get('totalChf') is not None:
        # Upgrade the same stored execution only with a newly parsed, complete
        # fee breakdown. Preserve every existing fact; never overwrite a conflict.
        fee = incoming.get('feeEvidence')
        if previous.get('feeEvidence') is not None or not isinstance(fee, dict):
            return False
        if (fee.get('scope') != 'single-execution' or fee.get('tariffConfirmed') is not False
                or fee.get('sumChecked') is not True):
            return False
        values = [fee.get(k) for k in ('autoFxChf', 'transactionChf')]
        if any(type(v) not in (int, float) or not math.isfinite(v) or v < 0 for v in values):
            return False
        costs = incoming.get('costsChf')
        if type(costs) not in (int, float) or not math.isfinite(costs) or abs(sum(values)-costs) > .015:
            return False
        descriptive = {'reason', 'sourceKind', 'attachmentCount'}
        if any(v is not None and incoming.get(k) != v
               for k, v in previous.items() if k not in descriptive):
            return False
    identity = ('orderIdDigest', 'isin', 'side', 'quantity', 'priceEur')
    if any(previous.get(k) is None or previous.get(k) != incoming.get(k) for k in identity):
        return False
    clock = 'executedAt' if previous.get('executedAt') else 'executedLocal'
    if not previous.get(clock) or previous.get(clock) != incoming.get(clock):
        return False
    for key in ('grossChf', 'totalChf', 'costsChf', 'fxEurPerChf'):
        old, new = previous.get(key), incoming.get(key)
        if old is not None and old != new:
            return False
        if key != 'fxEurPerChf' and (type(new) not in (int, float) or not math.isfinite(new) or new < 0):
            return False
    gross, total, costs = (incoming[k] for k in ('grossChf', 'totalChf', 'costsChf'))
    expected = gross + costs if incoming.get('side') == 'BUY' else gross - costs
    return incoming.get('side') in ('BUY', 'SELL') and gross > 0 and total > 0 and abs(total - expected) <= .025
