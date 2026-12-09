"""Prepare the external inputs on the owner device from its verified local handoff."""
import hashlib
import json
import os
import re
import zipfile
from datetime import datetime
from pathlib import Path

import adaptive_learning as learning
from paper_classic_writer import COHORT, ROOT, encoded

EXPORT='7cb96b1e06beaa53dce3a76d7239c8533cf5c8ded7cd0cc534a1efb9d6198f1d'
EXPECTED='2337776158b70c355fe7093c750988eb34f7f8d0c0a80a92b980254993fc341b'
SOURCE=Path.home()/'bob-sicher/kontoexport-20261206/paper-konten.zip'


def field(raw):
    escapes={b'b':b'\b',b'f':b'\f',b'n':b'\n',b'r':b'\r',b't':b'\t',b'v':b'\v',b'\\':b'\\'}
    return re.sub(rb'\\(.)',lambda m:escapes[m[1]],raw).decode()


def prepare():
    with SOURCE.open('rb') as f:
        if hashlib.file_digest(f,'sha256').hexdigest()!=EXPORT: raise ValueError('wrong source export')
        with zipfile.ZipFile(f) as z:
            manifest=json.loads(z.read('manifest.json'))
            proof=products=None
            for t in manifest['tables']:
                table=t['name']
                if table not in ('bob_rule_learning','bob_paper_products'): continue
                data=z.read(t['file'])
                if hashlib.sha256(data).hexdigest()!=t['sha256']: raise ValueError('segment digest')
                for row in data.splitlines():
                    values=dict(zip([c[0] for c in t['columns']],row.split(b'\t'),strict=True))
                    if table=='bob_paper_products' and values['id']==b'1':
                        payload=json.loads(field(values['payload']))
                        products=payload['products']
                    if table=='bob_rule_learning' and values['id']==learning.ID.encode():
                        state=json.loads(field(values['state']))
                        if state['protocol']!=learning.PROTOCOL: raise ValueError('protocol changed')
                        proof=dict(kind='classic-verified-collection-v1',cohort=COHORT,sourceSha256=EXPORT,
                            segmentSha256=t['sha256'],protocolSha256=hashlib.sha256(encoded(state['protocol']).encode()).hexdigest(),
                            snapshotAt=int(datetime.fromisoformat(manifest['sourceCreatedAt']).timestamp()*1000),
                            state={k:state[k] for k in ('phase','active','startedAt','selectionEnds','validationEnds','lastCheckedAt','campaign')})
    if proof is None or hashlib.sha256(encoded(proof).encode()).hexdigest()!=EXPECTED: raise ValueError('proof mismatch')
    if not products or len(products)>12: raise ValueError('source product universe missing')
    ROOT.mkdir(exist_ok=True,parents=True,mode=0o700)
    for name,content in [('policy.json',encoded(proof)),('products.json',encoded(dict(products=products)))]:
        dest=ROOT/name
        if dest.exists() and dest.read_text()!=content: raise ValueError('existing input differs: '+name)
        if not dest.exists():
            tmp=ROOT/(name+'.'+str(os.getpid())+'.tmp')
            tmp.write_text(content);os.replace(tmp,dest)
    print(json.dumps(dict(verified=True,products=len(products),policyDigest=EXPECTED)))


if __name__=='__main__':
    os.umask(0o077)
    prepare()
