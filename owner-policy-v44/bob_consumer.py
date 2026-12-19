"""Bob-side consumer for *virtual* tests and metadata views, no broker order paths.
Caller supplies separately enrolled read-only P-256 signer. No owner private key.
An unavailable service denies permission; no downgrade to a local permissive value.
"""
import base64, json, secrets, time, urllib.request, urllib.error, ssl
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives import hashes
URL = 'https://bob-owner-policy-v44.robsimon.workers.dev/v44/bob'
DOMAIN = b'BOB-OWNER-POLICY-V44\0'
class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self,*args,**kwargs): return None
class BobPolicyConsumer:
    def __init__(self, key):
        if not isinstance(key,ec.EllipticCurvePrivateKey) or not isinstance(key.curve,ec.SECP256R1): raise ValueError('Dedicated P-256 reader key required')
        self._key=key
        self._opener=urllib.request.build_opener(NoRedirect(),urllib.request.HTTPSHandler(context=ssl.create_default_context()))
    def _request(self,action,body):
        payload=json.dumps({'audience':'bob-v44-policy-consumer','timestamp':int(time.time()),'nonce':secrets.token_hex(16),'action':action,'body':body},separators=(',',':')).encode()
        signature=self._key.sign(DOMAIN+payload,ec.ECDSA(hashes.SHA256()))
        data=json.dumps({'payload':base64.b64encode(payload).decode(),'signature':base64.b64encode(signature).decode()}).encode()
        with self._opener.open(urllib.request.Request(URL,data=data,headers={'Content-Type':'application/json'},method='POST'),timeout=10) as resp:
            if resp.status!=200 or resp.geturl()!=URL: raise ValueError('Unconfirmed policy')
            raw=resp.read(4097)
            if len(raw)>4096: raise ValueError('Oversized response')
        j=json.loads(raw)
        if j.get('ok') is not True or type(j.get('result')) is not dict: raise ValueError('Unconfirmed policy')
        r=j['result']
        if type(r.get('revision')) is not int or r['revision']<0 or type(r.get('allowed')) is not bool: raise ValueError('Malformed policy')
        return r
    def virtual_test_permitted(self,amount):
        if type(amount) is not int or not 0<amount<=1000: return False
        try:
            r=self._request('evaluate-simulation',{'amount':amount,'mode':'simulation'})
            return r.get('scope')=='virtual-only' and r['allowed'] is True
        except Exception: return False
    def metadata_policy(self):
        try:
            r=self._request('metadata-policy',{})
            if r.get('scope')!='metadata-only' or r.get('retention') not in (5,10,20) or not r['allowed']: return None
            return {'revision':r['revision'],'retention':r['retention']}
        except Exception: return None
