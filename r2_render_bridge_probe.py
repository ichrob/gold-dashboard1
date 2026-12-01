"""Render-to-Cloudflare synthetic archive connection protocol.

No production configuration or credentials are created here. Only a single
fixed synthetic probe is permitted. The receiving worker must atomically
consume the nonce before doing any R2 operation; replay and failure cannot
authorize archive transfers. Never use a billing or push credential.
"""
import hashlib
import hmac
import json
import re
import secrets
import time
import urllib.error
import urllib.parse
import urllib.request

PROBE = "bob-r2-render-canary-v1"
PATH = "/v1/synthetic-probe"
BODY = json.dumps({"probe":PROBE},separators=(",",":")).encode("ascii")
MAX_REPLY = 1024


def sign_probe(secret, *, now=None, nonce=None):
    if type(secret) is not bytes or len(secret)!=32:
        raise ValueError("dedicated-bridge-key-required")
    if now is None:
        now=int(time.time())
    if nonce is None:
        nonce=secrets.token_hex(16)
    if type(now) is not int or not 0<now<10**11 or not isinstance(nonce,str) or not re.fullmatch("[0-9a-f]{32}",nonce):
        raise ValueError("invalid-probe-challenge")
    message=("BOB-R2-CANARY-V1\nPOST\n"+PATH+"\n"+str(now)+"\n"+nonce+"\n"+hashlib.sha256(BODY).hexdigest()).encode("ascii")
    return {"Content-Type":"application/json","X-Bob-Timestamp":str(now),
            "X-Bob-Nonce":nonce,"X-Bob-Signature":hmac.new(secret,message,hashlib.sha256).hexdigest()}


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self,req,fp,code,msg,headers,newurl):
        return None


def probe_once(origin, secret, *, verified_origin, enabled=False):
    """Bounded outbound probe; requires operator-verified exact HTTPS origin."""
    if enabled is not True or not isinstance(origin,str) or origin!=verified_origin:
        raise ValueError("bridge-not-enabled")
    parsed=urllib.parse.urlsplit(origin)
    if (parsed.scheme!="https" or not parsed.hostname or parsed.port is not None
            or not parsed.hostname.endswith(".workers.dev")
            or parsed.username or parsed.password or parsed.path or parsed.query or parsed.fragment):
        raise ValueError("bridge-origin-invalid")
    request=urllib.request.Request(origin+PATH,data=BODY,headers=sign_probe(secret),method="POST")
    opener=urllib.request.build_opener(urllib.request.ProxyHandler({}),_NoRedirect())
    try:
        with opener.open(request,timeout=10) as response:
            raw=response.read(MAX_REPLY+1)
        if len(raw)>MAX_REPLY:
            return "reply-unverified"
        reply=json.loads(raw)
        if reply=={"probe":PROBE,"verified":True,"syntheticOnly":True}:
            return "synthetic-probe-confirmed"
    except (OSError,ValueError):
        pass
    return "probe-unconfirmed-no-retry"
