"""Bounded AgentMail PDF attachment retrieval for DEGIRO email staging.

This is untrusted external material. It is never persisted or executed: only
sanitized results of the existing strict trade_document_import parser survive.
"""
import io
import ipaddress
import json
import os
import socket
from http.client import HTTPSConnection
from urllib.parse import quote, unquote, urlsplit
import trade_document_import

INBOX = "bob-degiro@agentmail.to"
API_HOST = "api.agentmail.to"
MAX_PDF_SIZE = 3 * 1024 * 1024
MAX_TEXT_SIZE = 160 * 1024
MAX_ATTACHMENTS = 3
MAX_MAIL_ID = 250


class FetchError(Exception):
    """Transient/unconfigured attachment failure. Do not acknowledge silently."""


def _https_url(url):
    if (not isinstance(url, str) or len(url) > 4096 or '\\' in url
            or any(ord(char) <= 32 or ord(char) >= 127 for char in url)):
        raise FetchError("invalid attachment URL")
    try:
        v = urlsplit(url)
        host = (v.hostname or "").lower()
        if (v.scheme != "https" or v.username is not None or v.password is not None or v.port not in (None, 443)
                or v.fragment or not host):
            raise FetchError("invalid attachment URL")
    except ValueError:
        raise FetchError("invalid attachment URL") from None
    return v


def safe_signed_url(url):
    """Keep the provider signature intact; the transport pins public DNS below."""
    host = _https_url(url).hostname.lower()
    if not (host == "storage.googleapis.com"
            or host.endswith((".cloudfront.net", ".amazonaws.com", ".agentmail.to",
                              ".agentmail.cc", ".r2.dev"))):
        raise FetchError("untrusted attachment host")
    return url


def _metadata_url(mid, aid):
    for value in (mid, aid):
        if (not isinstance(value, str) or not 1 <= len(value) <= MAX_MAIL_ID
                or value in ('.', '..') or any(c in value for c in '/\\')
                or any(ord(c) < 32 or ord(c) == 127 for c in value)):
            raise FetchError("invalid attachment identity")
    return (f"https://{API_HOST}/v0/inboxes/{quote(INBOX, safe='')}/messages/"
            f"{quote(mid, safe='')}/attachments/{quote(aid, safe='')}")


def _authenticated_metadata_url(url):
    value = _https_url(url)
    parts = value.path.split('/')
    if (value.hostname != API_HOST or value.query or len(parts) != 8
            or parts[:5] != ['', 'v0', 'inboxes', quote(INBOX, safe=''), 'messages']
            or parts[6] != 'attachments'):
        raise FetchError("invalid authenticated attachment endpoint")
    expected = _metadata_url(unquote(parts[5]), unquote(parts[7]))
    if url != expected:
        raise FetchError("invalid authenticated attachment endpoint")
    return expected


def _public_socket(address, timeout, source_address=None):
    """Resolve once, reject every non-public answer, dial only those addresses."""
    host, port = address
    if port != 443 or source_address is not None:
        raise FetchError("invalid attachment connection")
    answers = socket.getaddrinfo(host, port, type=socket.SOCK_STREAM,
                                 proto=socket.IPPROTO_TCP)
    if not answers:
        raise FetchError("attachment host unavailable")
    for family, kind, proto, _, target in answers:
        ip = ipaddress.ip_address(target[0])
        if (family not in (socket.AF_INET, socket.AF_INET6) or target[1] != 443
                or not ip.is_global or ip.is_multicast or ip.is_reserved):
            raise FetchError("non-public attachment address")
    last_error = None
    for family, kind, proto, _, target in answers:
        connection = socket.socket(family, kind, proto)
        try:
            connection.settimeout(timeout)
            connection.connect(target)
            return connection
        except OSError as exc:
            connection.close()
            last_error = exc
    raise FetchError("attachment connection unavailable") from last_error


class _PublicHTTPSConnection(HTTPSConnection):
    def connect(self):
        if self._tunnel_host:
            raise FetchError("attachment proxy tunnel is not allowed")
        self._create_connection = _public_socket
        # Standard HTTPS retains certificate validation and original-host SNI.
        super().connect()


def http_get(url, headers=None, limit=MAX_TEXT_SIZE, timeout=5):
    # Enforce the URL boundary here as well as at the metadata caller. API
    # credentials belong only to this mailbox's exact attachment endpoint.
    headers = headers or {"Accept": "application/json"}
    if (not isinstance(headers, dict) or any(not isinstance(key, str)
            or key.lower() not in ('accept', 'authorization')
            or not isinstance(value, str) or '\r' in value or '\n' in value
            for key, value in headers.items())
            or len({key.lower() for key in headers}) != len(headers)):
        raise FetchError("invalid attachment request headers")
    if any(key.lower() == 'authorization' for key in headers):
        url = _authenticated_metadata_url(url)
    else:
        url = safe_signed_url(url)
    destination = _https_url(url)
    target = destination.path or '/'
    # Preserve signed path/query bytes, including an empty trailing query.
    if '?' in url:
        target += '?' + destination.query
    connection = _PublicHTTPSConnection(destination.hostname, 443, timeout=timeout)
    try:
        # A request target cannot choose the connection's authority. This
        # direct transport has no proxy or redirect machinery.
        connection.request('GET', target, headers={
            'Host': destination.netloc, 'Connection': 'close', **headers})
        with connection.getresponse() as response:
            if not 200 <= response.status < 300:
                raise FetchError("attachment HTTP status rejected")
            data = response.read(limit + 1)
    except FetchError:
        raise
    except Exception as exc:
        raise FetchError("attachment request failed") from exc
    finally:
        connection.close()
    if len(data) > limit:
        raise FetchError("attachment exceeds size limit")
    return data


def pdf_text(pdf_bytes):
    """Local best-effort extraction; AgentMail's text_url is preferred."""
    if not pdf_bytes.startswith(b"%PDF-"):
        raise FetchError("invalid PDF magic")
    try:
        from pypdf import PdfReader  # Optional fallback when installed.
        reader = PdfReader(io.BytesIO(pdf_bytes), strict=True)
        if reader.is_encrypted or not 0 < len(reader.pages) <= 8:
            raise FetchError("encrypted or oversized PDF")
        result = "\n".join((p.extract_text() or "") for p in reader.pages)
        return result[:MAX_TEXT_SIZE] if result else None
    except FetchError:
        raise
    except Exception:
        return None


def fetch_pdf_confirmation(message, api_key, get=http_get):
    """Fetch PDF via AgentMail auth metadata + expiring signed CDN URLs.

    Requires a trusted, verified webhook and exact mailbox/sender checks at
    the caller. No arbitrary webhook-provided URLs are followed.
    """
    if not isinstance(message, dict) or message.get("inbox_id") != INBOX:
        return {"status": "incomplete", "reason": "PDF nicht Bobs Postfach zugeordnet"}
    mid = message.get("message_id")
    if not isinstance(mid, str) or not 1 <= len(mid) <= MAX_MAIL_ID:
        return {"status": "incomplete", "reason": "AgentMail-Nachrichtenkennung fehlt"}
    attachments = message.get("attachments") or []
    if not isinstance(attachments, list) or len(attachments) > 30:
        return {"status": "incomplete", "reason": "Ungültige Anhänge"}
    candidates = []
    for a in attachments:
        if not isinstance(a, dict):
            return {"status": "incomplete", "reason": "Ungültige Anhänge"}
        filename = str(a.get("filename") or "")
        content_type = str(a.get("content_type") or "").lower()
        if not (filename.lower().endswith(".pdf") or content_type == "application/pdf"):
            continue
        size = a.get("size")
        aid = a.get("attachment_id")
        if (type(size) is not int or not 0 < size <= MAX_PDF_SIZE
                or not isinstance(aid, str) or not 1 <= len(aid) <= MAX_MAIL_ID
                or content_type not in ("application/pdf", "application/octet-stream", "")
                or (filename and not filename.lower().endswith(".pdf"))):
            return {"status": "incomplete", "reason": "PDF-Typ oder PDF-Größe unzulässig"}
        candidates.append(a)
    if not candidates:
        return None
    if len(candidates) > MAX_ATTACHMENTS:
        return {"status": "incomplete", "reason": "Zu viele PDF-Anhänge"}
    if not api_key or len(api_key) < 12:
        raise FetchError("AgentMail PDF API access is not configured")

    parsed = []
    for a in candidates:
        aid = a["attachment_id"]
        endpoint = _metadata_url(mid, aid)
        body = get(endpoint,
                   {"Authorization": "Bearer " + api_key, "Accept": "application/json"},
                   limit=8192, timeout=5)
        try:
            info = json.loads(body)
        except (ValueError, UnicodeDecodeError) as exc:
            raise FetchError("invalid AgentMail metadata") from exc
        if not isinstance(info, dict) or info.get("attachment_id") != aid:
            raise FetchError("attachment identity mismatch")
        download_url = safe_signed_url(info.get("download_url"))
        raw = get(download_url, {"Accept": "application/pdf"},
                  limit=MAX_PDF_SIZE, timeout=8)
        if not raw.startswith(b"%PDF-"):
            raise FetchError("attachment is not a PDF")
        # If available, use AgentMail's own parsed text for exact table cells.
        # Otherwise attempt the optional local extractor without guessing.
        text = None
        if info.get("text_url"):
            text_url = safe_signed_url(info["text_url"])
            raw_text = get(text_url, {"Accept": "text/plain"},
                           limit=MAX_TEXT_SIZE, timeout=5)
            try:
                text = raw_text.decode("utf-8")
            except UnicodeDecodeError as exc:
                raise FetchError("PDF text encoding unsupported") from exc
        if not text:
            text = pdf_text(raw)
        if not text:
            parsed.append({"status": "incomplete", "reason": "PDF-Text nicht lesbar"})
        else:
            parsed.append(trade_document_import.parse_document_text(text))
    accepted = [x for x in parsed if x.get("status") == "pending-review"]
    if len(accepted) == 1 and len(parsed) == 1:
        result = dict(accepted[0])
        result["attachmentCount"] = 1
        result["sourceKind"] = "AgentMail-DEGIRO-PDF"
        result["reason"] = "Automatisch gelesener PDF-Anhang – nur zur Prüfung, keine aktive Position"
        return result
    if not accepted and len(parsed) == 1:
        return parsed[0]
    return {"status": "incomplete", "reason": "Mehrere/uneindeutige PDF-Handelsbelege"}


def enrich_event(event, record, allowed_sender, api_key, get=http_get):
    """Only fetch for a verified allowed forwarder on the correct inbox."""
    if not isinstance(event, dict) or event.get("event_type") != "message.received":
        return record
    message = event.get("message")
    if not isinstance(message, dict) or message.get("inbox_id") != INBOX:
        return record
    # Reuse the production sender/recipient check; any rejection is terminal.
    import trade_email_import
    allowed = trade_email_import.import_event(event, allowed_sender)
    if allowed["status"] in ("sender-unconfirmed",):
        return allowed
    if allowed["status"] == "ignored" and allowed.get("reason") != "Keine DEGIRO-Bestätigung":
        return allowed
    result = fetch_pdf_confirmation(message, api_key, get=get)
    return result if result is not None else record
