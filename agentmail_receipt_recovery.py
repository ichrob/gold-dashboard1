"""Bounded read-only recovery of DEGIRO confirmations already in AgentMail.

Webhook remains primary. Never send or forward emails, place broker orders,
persist raw bodies or read another inbox. HTTP requests are restricted to
AgentMail's exact v0 API endpoint and the configured private Bob push service.
"""
import datetime as dt
import hashlib
import json
import os
import time
from urllib.parse import quote, urlencode
from urllib.request import Request, urlopen

import trade_email_import
import trade_attachment_import

INBOX = "bob-degiro@agentmail.to"
BASE = "https://api.agentmail.to/v0/inboxes/" + quote(INBOX, safe="") + "/messages"
MAX_LIST = 30
PAGE_SIZE = 5
MAX_MESSAGE_BYTES = 130000
_message_cache = {}
SUCCESS_SECONDS = 300
RECHECK_SECONDS = 900
MAX_PROGRESS = 60


def poll_seconds():
    """Configurable fallback cadence; webhook stays immediate."""
    try:
        return max(30, min(900, int(os.environ.get("BOB_EMAIL_RECOVERY_INTERVAL_SECONDS", SUCCESS_SECONDS))))
    except (TypeError, ValueError):
        return SUCCESS_SECONDS


def retry_seconds(failures, interval):
    return min(interval, 300, 30 * 2 ** min(max(0, failures - 1), 4))


class RecoveryProgress:
    """Bounded receipt digests, seeded from the existing durable import table.

    Never persist raw bodies or treat a missing receipt as acknowledged.
    Recheck even confirmed receipts periodically to retain reconciliation
    and enrichment recovery. A restart reuses only exact stored evidence.
    """
    def __init__(self, clock=time.monotonic):
        self.clock = clock
        self.confirmed = {}

    @staticmethod
    def identity(payload):
        mid, record = payload.get("messageId"), payload.get("record")
        if not isinstance(mid, str) or not 1 <= len(mid) <= 200 or not isinstance(record, dict):
            raise ValueError("Invalid recovery receipt")
        return mid, hashlib.sha256(json.dumps(
            record, sort_keys=True, separators=(",", ":"), allow_nan=False
        ).encode()).digest()

    def known(self, payload):
        mid, digest = self.identity(payload)
        old = self.confirmed.get(mid)
        return bool(old and old[0] == digest and 0 <= self.clock() - old[1] < RECHECK_SECONDS)

    def acknowledge(self, payload):
        mid, digest = self.identity(payload)
        self.confirmed.pop(mid, None)
        self.confirmed[mid] = (digest, self.clock())
        if len(self.confirmed) > MAX_PROGRESS:
            self.confirmed.pop(next(iter(self.confirmed)))

    def seed(self, report):
        if not isinstance(report, dict) or report.get("ok") is not True:
            raise ValueError("Import receipt report unconfirmed")
        items = report.get("items")
        if not isinstance(items, list) or len(items) > 30:
            raise ValueError("Invalid import receipt report")
        for item in items:
            if (not isinstance(item, dict) or item.get("version") != trade_email_import.VERSION
                    or not isinstance(item.get("result"), dict)
                    or item["result"].get("status") != "pending-review"):
                continue
            self.acknowledge({"messageId": item.get("messageId"), "record": item["result"]})


def _private_request(push_base, push_token, path, data, cap):
    if not (push_base and push_token):
        raise ValueError("Private import unavailable")
    base = push_base.rstrip("/")
    if not base.startswith(("https://", "http://")):
        base = "http://" + base
    request = Request(base + path, data=data, method="POST",
                      headers={"Content-Type": "application/json", "X-Bob-Push-Token": push_token})
    from urllib.request import build_opener
    from bob_auth import NoRedirect
    with build_opener(NoRedirect()).open(request, timeout=10) as response:
        raw = response.read(cap + 1)
    if len(raw) > cap:
        raise ValueError("Private import response too large")
    result = json.loads(raw)
    if not isinstance(result, dict) or result.get("ok") is not True:
        raise ValueError("Private import not acknowledged")
    return result


def load_progress(progress, push_base, push_token):
    if not (push_base and push_token):
        return
    progress.seed(_private_request(push_base, push_token, "/email-import/read", b"{}", 262144))


def _read_error(code, byte_limit, observed_bytes):
    # Fixed diagnostic fields only: no URL, message ID, body or exception text.
    print("BOB_EMAIL_RECOVERY_READ code="+code+" cap="+str(byte_limit)+
          " observedBytes="+str(observed_bytes), flush=True)
    return ValueError("AgentMail-Antwort nicht lesbar")


def api_json(url, api_key, byte_limit):
    if not isinstance(url,str) or not url.startswith(BASE) or len(url)>1200:
        raise ValueError("AgentMail-Pfad nicht erlaubt")
    request=Request(url,headers={"Authorization":"Bearer "+api_key,
                                 "Accept":"application/json"},method="GET")
    with urlopen(request, timeout=8) as response:
        content=response.read(byte_limit+1)
    if len(content)>byte_limit:
        raise _read_error("response-size-limit", byte_limit, len(content))
    try:
        result=json.loads(content)
    except (ValueError, UnicodeDecodeError):
        raise _read_error("invalid-json", byte_limit, len(content)) from None
    if not isinstance(result,dict):
        raise _read_error("invalid-json-shape", byte_limit, len(content))
    return result


def _message_items(api_key, after, fetch):
    """Read small metadata pages without raising the byte or total-item caps."""
    token = None
    tokens = set()
    total = 0
    for _ in range(MAX_LIST // PAGE_SIZE):
        params = {"limit": PAGE_SIZE, "after": after}
        if token is not None:
            params["page_token"] = token
        page = fetch(BASE+"?"+urlencode(params), api_key, 70000)
        messages = page.get("messages")
        if not isinstance(messages, list) or len(messages) > PAGE_SIZE:
            raise _read_error("invalid-message-list", PAGE_SIZE,
                              len(messages) if isinstance(messages, list) else 0)
        for item in messages:
            total += 1
            yield item
        token = page.get("next_page_token")
        if token is None:
            return
        if not isinstance(token, str) or not 1 <= len(token) <= 512 or token in tokens:
            raise _read_error("invalid-page-token", PAGE_SIZE, total)
        tokens.add(token)
    print("BOB_EMAIL_RECOVERY_LIST status=bounded messages="+str(total), flush=True)


def recover(api_key, allowed_sender, fetch=api_json, now=None, lookback_days=7):
    """Return only sanitized, source-labelled receipts, not email bodies."""
    if not api_key or len(api_key)<12 or not allowed_sender:
        return []
    now=now or dt.datetime.now(dt.timezone.utc)
    if now.tzinfo is None:
        raise ValueError("UTC-Zeitbezug fehlt")
    if type(lookback_days) is not int or not 1 <= lookback_days <= 45:
        raise ValueError("Beleg-Zeitfenster muss zwischen 1 und 45 Tagen liegen")
    after=(now-dt.timedelta(days=lookback_days)).isoformat().replace("+00:00","Z")
    outputs=[]
    seen=set()
    for item in _message_items(api_key, after, fetch):
        if not isinstance(item,dict) or item.get("inbox_id")!=INBOX:
            continue
        mid=item.get("message_id")
        if not isinstance(mid,str) or not 1<=len(mid)<=200 or mid in seen:
            continue
        seen.add(mid)
        if "received" not in (item.get("labels") or []):
            continue
        attachments=item.get("attachments") or []
        has_pdf=isinstance(attachments,list) and any(
            isinstance(a,dict) and (str(a.get("filename") or "").lower().endswith(".pdf")
            or a.get("content_type")=="application/pdf") for a in attachments)
        if not has_pdf and not str(item.get("subject") or "").lower().startswith(("degiro", "wg: degiro","wg: degiro")):
            continue
        cache_key=(mid,item.get('updated_at'),item.get('size'))
        cached=_message_cache.get(cache_key) if fetch is api_json else None
        if cached and time.monotonic()-cached[0]<300:
            outputs.append(cached[1]);continue
        detail=fetch(BASE+"/"+quote(mid,safe=""),api_key,MAX_MESSAGE_BYTES)
        if detail.get("message_id")!=mid or detail.get("inbox_id")!=INBOX:
            continue
        event={"type":"event","event_type":"message.received",
               "message":{**detail,"inbox_id":INBOX}}
        record=trade_email_import.import_event(event,allowed_sender)
        # Reuse the webhook's bounded, sender-checked PDF path, including
        # historical attachments whose subject does not name the broker.
        record=trade_attachment_import.enrich_event(event,record,allowed_sender,api_key)
        if record.get("status")=="pending-review":
            parsed={"messageId":mid,"record":record}
            outputs.append(parsed)
            if fetch is api_json:
                if len(_message_cache)>60:_message_cache.clear()
                _message_cache[cache_key]=(time.monotonic(),parsed)
    return outputs


def submit(records,push_base,push_token,progress=None):
    """Signed private import; only acknowledged exact receipts are suppressed."""
    if not (push_base and push_token):
        return 0
    done=0
    for payload in records:
        if progress is not None and progress.known(payload):
            continue
        data=json.dumps(payload,separators=(",",":"),allow_nan=False).encode()
        if len(data)>7000:raise ValueError("Belegdaten zu groß")
        result=_private_request(push_base,push_token,"/email-import/receive",data,4096)
        if type(result.get("new")) is not bool:
            raise ValueError("Invalid import acknowledgement")
        if progress is not None:
            progress.acknowledge(payload)
        done+=1
    return done
