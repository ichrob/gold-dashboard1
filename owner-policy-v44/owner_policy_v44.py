"""V44 policy administration. Isolated, no broker, GitHub or live-order operations.

Trusted enrollment supplies a pinned ECDSA P-256 public key out of band. The
server does not infer biometrics from a signature; production enrollment must
verify the device's user-authentication-bound key. TLS is mandatory at ingress.
"""
import base64, hashlib, json, secrets, sqlite3, time
from contextlib import closing
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives import hashes
from cryptography.exceptions import InvalidSignature

OPTIONS = {'limit': (25,50,100,250,500,1000), 'window': (60,120,300),
           'retention': (5,10,20), 'role': ('read','review')}
DEFAULT = {'limit':100,'window':120,'retention':10,'role':'review'}
FIXED = {'realOrders':'not-authorized-by-policy', 'authentication':'required',
         'privacyBaseConsent':'unchanged','brokerAndGitHubPermissions':'unchanged'}
MAX_REQUEST=8192
class Rejected(Exception): pass

def require(ok, why):
    if not ok: raise Rejected(why)

def encode(x): return json.dumps(x, sort_keys=True, separators=(',',':'), ensure_ascii=True)
def digest(x): return hashlib.sha256(encode(x).encode()).hexdigest()
def parse(raw):
    def unique(items):
        out={}
        for k,v in items:
            require(k not in out, 'duplicate field'); out[k]=v
        return out
    return json.loads(raw, object_pairs_hook=unique, parse_constant=lambda _: (_ for _ in ()).throw(Rejected('nonfinite')))
def checked(p):
    require(type(p) is dict and set(p)==set(OPTIONS),'unknown or missing policy field')
    for key, options in OPTIONS.items():
        require(any(type(p[key]) is type(v) and p[key]==v for v in options),'invalid '+key)
    return dict(p)

def allows_simulation(p, amount, mode):
    p=checked(p)
    return mode=='simulation' and type(amount) is int and 0<amount<=p['limit']

def allows_metadata(p): return checked(p)['role']=='review'

def integration_checks(p):
    p=checked(p)
    tests={'simulation_at_limit':allows_simulation(p,p['limit'],'simulation'),
           'simulation_over_limit_denied':not allows_simulation(p,p['limit']+1,'simulation'),
           'negative_denied':not allows_simulation(p,-1,'simulation'),
           'bool_denied':not allows_simulation(p,True,'simulation'),
           'live_order_denied':not allows_simulation(p,1,'live'),
           'broker_order_denied':not allows_simulation(p,1,'broker'),
           'bounded_approval':p['window'] in OPTIONS['window'],
           'bounded_metadata_view':p['retention'] in OPTIONS['retention'],
           'metadata_access':allows_metadata(p)==(p['role']=='review'),
           'fixed_protections':FIXED=={'realOrders':'not-authorized-by-policy','authentication':'required','privacyBaseConsent':'unchanged','brokerAndGitHubPermissions':'unchanged'}}
    require(all(tests.values()),'integration checks failed'); return tests

class PolicyService:
    def __init__(self, db_path, public_key, audience, clock=time.time):
        require(isinstance(public_key,ec.EllipticCurvePublicKey) and isinstance(public_key.curve,ec.SECP256R1),'P-256 key required')
        require(isinstance(audience,str) and 8<=len(audience)<=160,'specific audience required')
        self.db_path=db_path; self.key=public_key; self.audience=audience; self.clock=clock
        with closing(self._db()) as db, db:
            db.executescript('''CREATE TABLE IF NOT EXISTS state(id INTEGER PRIMARY KEY CHECK(id=1),rev INTEGER NOT NULL, policy TEXT NOT NULL, previous TEXT, head TEXT NOT NULL);
            CREATE TABLE IF NOT EXISTS nonce(id TEXT PRIMARY KEY,expires INTEGER NOT NULL);
            CREATE TABLE IF NOT EXISTS drafts(id TEXT PRIMARY KEY, expires INTEGER NOT NULL, body TEXT NOT NULL);
            CREATE TABLE IF NOT EXISTS journal(rev INTEGER PRIMARY KEY,body TEXT NOT NULL,previous_hash TEXT NOT NULL,hash TEXT NOT NULL);''')
            db.execute('INSERT OR IGNORE INTO state VALUES(1,0,?,NULL,?)',(encode(DEFAULT),'0'*64))
    def _db(self):
        db=sqlite3.connect(self.db_path, timeout=5)
        db.row_factory=sqlite3.Row; return db
    def _state(self,db):
        r=db.execute('SELECT * FROM state WHERE id=1').fetchone()
        require(r is not None,'state missing')
        return dict(revision=r['rev'],policy=checked(parse(r['policy'])),previous=checked(parse(r['previous'])) if r['previous'] else None,head=r['head'])
    def _verify_journal(self,db,s):
        prior='0'*64; active=DEFAULT; rev=0; previous=None
        for row in db.execute('SELECT * FROM journal ORDER BY rev'):
            x=parse(row['body']); rev+=1
            require(row['rev']==rev and x['revision']==rev and row['previous_hash']==prior and x['before']==active,'journal chain mismatch')
            require(row['hash']==digest({'previous':prior,'event':x}),'journal digest mismatch')
            previous=active; active=checked(x['after']); prior=row['hash']
        require(s['revision']==rev and s['head']==prior and s['policy']==active and s['previous']==previous,'state/journal mismatch')
    def _authenticate(self, envelope):
        require(type(envelope) is dict and set(envelope)=={'payload','signature'},'invalid envelope')
        try:
            raw=base64.b64decode(envelope['payload'],validate=True); sig=base64.b64decode(envelope['signature'],validate=True)
            require(0<len(raw)<=MAX_REQUEST and 0<len(sig)<=100,'invalid signing envelope')
            self.key.verify(sig, b'BOB-OWNER-POLICY-V44\0'+raw,ec.ECDSA(hashes.SHA256()))
            req=parse(raw.decode('utf-8'))
        except (InvalidSignature,ValueError,TypeError,UnicodeError) as exc: raise Rejected('signature or request invalid') from exc
        require(type(req) is dict and req.get('audience')==self.audience,'wrong audience')
        require(type(req.get('timestamp')) is int and abs(self.clock()-req['timestamp'])<=60,'expired request')
        nonce=req.get('nonce');require(type(nonce) is str and len(nonce)==32 and all(c in '0123456789abcdef' for c in nonce),'invalid nonce')
        require(type(req.get('body')) is dict and req.get('action') in ('read','preview','restore-preview','apply','journal') and set(req)=={'audience','timestamp','nonce','action','body'},'invalid request')
        return req
    def handle(self,envelope):
        req=self._authenticate(envelope); now=int(self.clock()); action=req['action']; body=req['body']
        db=self._db()
        try:
            db.execute('BEGIN IMMEDIATE'); db.execute('DELETE FROM nonce WHERE expires<?',(now,));db.execute('DELETE FROM drafts WHERE expires<=?',(now,))
            require(db.execute('SELECT COUNT(*) FROM nonce').fetchone()[0]<4096,'request limit')
            try: db.execute('INSERT INTO nonce VALUES(?,?)',(req['nonce'],now+121))
            except sqlite3.IntegrityError as exc: raise Rejected('replayed request') from exc
            s=self._state(db); self._verify_journal(db,s)
            if action=='read':
                require(not body,'invalid read')
                result={**s,'fixed':dict(FIXED),'options':OPTIONS,'scope':'policy-administration-only'}
            elif action=='journal':
                require(not body and allows_metadata(s['policy']),'metadata export not permitted')
                rows=db.execute('SELECT body, hash, previous_hash FROM journal ORDER BY rev DESC LIMIT ?',(s['policy']['retention'],)).fetchall()
                result={'revision':s['revision'],'head':s['head'],'entries':[dict(event=parse(r['body']),hash=r['hash'],previousHash=r['previous_hash']) for r in rows]}
            elif action in ('preview','restore-preview'):
                require(set(body)==({'expectedRevision','policy'} if action=='preview' else {'expectedRevision'}),'invalid preview')
                require(type(body['expectedRevision']) is int and body['expectedRevision']==s['revision'],'revision conflict')
                target=checked(body['policy']) if action=='preview' else s['previous']
                require(target is not None and target!=s['policy'],'no change')
                tests=integration_checks(target)
                require(db.execute('SELECT COUNT(*) FROM drafts').fetchone()[0]<64,'draft limit')
                draft={'id':secrets.token_hex(16),'revision':s['revision'],'before':s['policy'],'after':target,'mode':'restore' if action=='restore-preview' else 'change','expires':now+s['policy']['window'],'tests':tests,'fixed':dict(FIXED)}
                db.execute('INSERT INTO drafts VALUES(?,?,?)',(draft['id'],draft['expires'],encode(draft)))
                result={'draft':draft,'digest':digest(draft)}
            else:
                require(set(body)=={'draftId','digest'} and type(body['draftId']) is str and type(body['digest']) is str,'invalid apply')
                row=db.execute('SELECT body,expires FROM drafts WHERE id=?',(body['draftId'],)).fetchone()
                require(row is not None and row['expires']>now,'expired or consumed draft')
                d=parse(row['body']);require(digest(d)==body['digest'],'draft digest mismatch')
                require(d['revision']==s['revision'] and d['before']==s['policy'],'revision conflict')
                require(s['revision']<10000,'journal capacity; protected maintenance required')
                require(d['fixed']==FIXED and integration_checks(d['after'])==d['tests'],'integration mismatch')
                require(d['mode']!='restore' or d['after']==s['previous'],'rollback conflict')
                event={'revision':s['revision']+1,'time':now,'mode':d['mode'],'before':s['policy'],'after':d['after'],'draftDigest':body['digest']}
                h=digest({'previous':s['head'],'event':event})
                db.execute('INSERT INTO journal VALUES(?,?,?,?)',(event['revision'],encode(event),s['head'],h))
                db.execute('UPDATE state SET rev=?,policy=?,previous=?,head=? WHERE id=1',(event['revision'],encode(d['after']),encode(s['policy']),h))
                db.execute('DELETE FROM drafts')
                result=self._state(db); self._verify_journal(db,result)
                result.update(fixed=dict(FIXED),tests=d['tests'],scope='policy-administration-only')
            db.commit();return result
        except Exception:
            db.rollback();raise
        finally: db.close()

    def wsgi(self,environ,start_response):
        # Must be mounted behind a trusted TLS ingress; no auth exceptions/CORS.
        status='200 OK'
        try:
            require(environ.get('REQUEST_METHOD')=='POST' and environ.get('PATH_INFO')=='/v44/policy','unsupported route')
            require(environ.get('wsgi.url_scheme')=='https','TLS required')
            require(environ.get('CONTENT_TYPE','').split(';')[0]=='application/json','content type required')
            length=int(environ.get('CONTENT_LENGTH','0'));require(0<length<=MAX_REQUEST*2,'request size')
            raw=environ['wsgi.input'].read(length);require(len(raw)==length,'truncated request')
            response={'ok':True,'result':self.handle(parse(raw.decode('utf-8')))}
        except (Rejected,ValueError,TypeError,UnicodeError): status='403 Forbidden';response={'ok':False,'error':'request rejected'}
        except Exception: status='503 Service Unavailable';response={'ok':False,'error':'service unavailable'}
        data=encode(response).encode();start_response(status,[('Content-Type','application/json'),('Cache-Control','no-store'),('Content-Length',str(len(data)))])
        return [data]
