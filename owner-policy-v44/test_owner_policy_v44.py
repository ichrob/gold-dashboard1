import base64, io, itertools, json, os, sqlite3, tempfile, unittest, uuid
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives import hashes
from owner_policy_v44 import PolicyService, Rejected, DEFAULT, FIXED, OPTIONS, encode, integration_checks, allows_simulation

class TestV44(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup)
        self.path=os.path.join(self.tmp.name,'policies.sqlite');self.key=ec.generate_private_key(ec.SECP256R1());self.now=100000
        self.s=PolicyService(self.path,self.key.public_key(),'unit-owner-v44',lambda:self.now)
    def signed(self, action, body=None, *,key=None,stamp=None,audience='unit-owner-v44',nonce=None):
        raw=encode(dict(audience=audience,timestamp=self.now if stamp is None else stamp,nonce=nonce or uuid.uuid4().hex,action=action,body=body or {})).encode()
        return {'payload':base64.b64encode(raw).decode(),'signature':base64.b64encode((key or self.key).sign(b'BOB-OWNER-POLICY-V44\0'+raw,ec.ECDSA(hashes.SHA256()))).decode()}
    def call(self,a,b=None,**kw): return self.s.handle(self.signed(a,b,**kw))
    def preview(self,**changes):
        s=self.call('read');return self.call('preview',{'expectedRevision':s['revision'],'policy':dict(s['policy'],**changes)})
    def apply(self,d): return self.call('apply',{'draftId':d['draft']['id'],'digest':d['digest']})
    def test_read_and_all_combinations(self):
        self.assertEqual(self.call('read')['fixed'],FIXED)
        for values in itertools.product(*OPTIONS.values()):
            policy=dict(zip(OPTIONS,values));self.assertTrue(all(integration_checks(policy).values()));self.assertFalse(allows_simulation(policy,1,'live'))
    def test_approved_revision_readback_restore_and_log(self):
        p=self.preview(limit=50,window=60,retention=5)
        self.assertEqual(self.call('read')['revision'],0)
        a=self.apply(p);self.assertEqual((a['revision'],a['policy']['limit']),(1,50))
        self.assertEqual(self.call('read')['head'],a['head'])
        self.assertEqual(self.call('journal')['entries'][0]['event']['draftDigest'],p['digest'])
        r=self.call('restore-preview',{'expectedRevision':1});b=self.apply(r)
        self.assertEqual((b['revision'],b['policy']),(2,DEFAULT));self.assertEqual(len(self.call('journal')['entries']),2)
    def test_wrong_key_and_unsigned(self):
        with self.assertRaises(Rejected): self.call('read',key=ec.generate_private_key(ec.SECP256R1()))
        with self.assertRaises(Rejected):self.s.handle({'payload':'','signature':''})
    def test_request_expiry_audience_replay(self):
        with self.assertRaises(Rejected):self.call('read',stamp=self.now-61)
        with self.assertRaises(Rejected):self.call('read',audience='other-owner')
        p=self.signed('read');self.s.handle(p)
        with self.assertRaises(Rejected):self.s.handle(p)
    def test_expired_draft(self):
        d=self.preview(limit=25);self.now+=120
        with self.assertRaises(Rejected):self.apply(d)
        self.assertEqual(self.call('read')['revision'],0)
    def test_altered_digest_and_reused_draft(self):
        d=self.preview(limit=25)
        with self.assertRaises(Rejected):self.call('apply',{'draftId':d['draft']['id'],'digest':'0'*64})
        self.apply(d)
        with self.assertRaises(Rejected):self.apply(d)
    def test_stale_revision_and_parallel_previews(self):
        d=self.preview(limit=25);e=self.preview(limit=50);self.apply(d)
        with self.assertRaises(Rejected):self.apply(e)
        with self.assertRaises(Rejected):self.call('preview',{'expectedRevision':0,'policy':DEFAULT})
    def test_reject_all_protection_changes_and_bad_values(self):
        for key,val in [('realOrders',True),('authentication',False),('privacyBaseConsent',False),('brokerAndGitHubPermissions',True),('limit',True),('window',0),('retention',0),('role','admin')]:
            with self.assertRaises(Rejected): self.preview(**{key:val})
        self.assertEqual(self.call('read')['revision'],0)
    def test_read_role_limits_metadata_and_owner_still_can_restore(self):
        self.apply(self.preview(role='read'))
        with self.assertRaises(Rejected):self.call('journal')
        self.apply(self.call('restore-preview',{'expectedRevision':1}));self.assertEqual(len(self.call('journal')['entries']),2)
    def test_restart_and_corruption_fail_closed(self):
        self.apply(self.preview(limit=25));self.s=PolicyService(self.path,self.key.public_key(),'unit-owner-v44',lambda:self.now)
        self.assertEqual(self.call('read')['revision'],1)
        with sqlite3.connect(self.path) as db:db.execute('UPDATE journal SET hash=?',('0'*64,))
        with self.assertRaises(Rejected):self.call('read')
    def test_atomic_rollback_on_write_error(self):
        d=self.preview(limit=25)
        with sqlite3.connect(self.path) as db:db.execute("CREATE TRIGGER reject_update BEFORE UPDATE ON state BEGIN SELECT RAISE(ABORT,'injected fault'); END")
        with self.assertRaises(sqlite3.IntegrityError):self.apply(d)
        self.assertEqual(self.call('read')['revision'],0);self.assertEqual(len(self.call('journal')['entries']),0)
    def test_wsgi_integration_and_tls(self):
        def invoke(request,scheme='https',path='/v44/policy',method='POST'):
            raw=json.dumps(request).encode();code=[]
            data=self.s.wsgi({'REQUEST_METHOD':method,'PATH_INFO':path,'wsgi.url_scheme':scheme,'CONTENT_TYPE':'application/json','CONTENT_LENGTH':str(len(raw)),'wsgi.input':io.BytesIO(raw)},lambda s,h:code.append(s))
            return code[0],json.loads(b''.join(data))
        self.assertEqual(invoke(self.signed('read'),'http')[0],'403 Forbidden')
        self.assertEqual(invoke(self.signed('read'),path='/orders')[0],'403 Forbidden')
        self.assertEqual(invoke(self.signed('read'),method='GET')[0],'403 Forbidden')
        c,p=invoke(self.signed('preview',{'expectedRevision':0,'policy':dict(DEFAULT,limit=25)}));self.assertEqual(c,'200 OK')
        d=p['result'];c,r=invoke(self.signed('apply',{'draftId':d['draft']['id'],'digest':d['digest']}));self.assertEqual((c,r['result']['revision']),('200 OK',1))
        self.assertEqual(invoke(self.signed('read'))[1]['result']['policy']['limit'],25)

if __name__=='__main__':unittest.main(verbosity=2)
