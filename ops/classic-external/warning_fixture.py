"""Synthetic original-reference driver for the local Cloudflare review test."""
import hashlib
import json
from pathlib import Path
import sqlite3
import sys
import tempfile

sys.path.insert(0,str(Path(__file__).resolve().parents[2]))
import test_paper_classic_warning_review as fixture
import paper_classic_cloudflare as model


def packet(offset):
    data=fixture.inputs(offset,confirmation=offset>=300000)
    now=data['now'];rows={};revisions={}
    for tf,n in {'1m':1,'5m':5,'15m':15,'30m':30,'1h':60,'4h':240}.items():
        step=n*60000
        rows[tf]=[json.dumps(dict(openTime=(now//step-200+i)*step,open=4000,close=4000,
            low=3998,high=4001,source='biquote · XAU/USD Broker/MT5',instrument='XAU/USD',
            isOpen=False,providerIsOpen=False,estimated=False)) for i in range(200)]
        revisions[tf]=dict(revision=offset//30000+1,digest=hashlib.sha256(('['+','.join(rows[tf])+']').encode()).hexdigest())
    version='entry-filter-v2-guarded:baseline'
    data['market']['learningPolicy']=version
    sample=dict(now=now,spots=data['bundle']['spots'],classicMarket=data['market'],monitoring={},
        classicInputStatus='policy-confirmed',barRows=rows,revisions=revisions,
        classicPolicy=dict(version=version,sourceDigest='2337776158b70c355fe7093c750988eb34f7f8d0c0a80a92b980254993fc341b',
            issuedAt=now,expiresAt=now+120000))
    return dict(sample=sample,selections=data['selections'],quotes=data['quotes'])


def reference(before,packet):
    sample=packet['sample'];market=dict(sample['classicMarket'])
    if market.get('confirmationAt') is None and market['entryTiming']=='five-minute-confirmation':
        market['confirmationAt']=market['analysisBarAt']+300000
    bundle=dict(spots=sample['spots'],history={'bars_by_tf':{'5m':list(map(json.loads,sample['barRows']['5m']))}})
    with tempfile.TemporaryDirectory() as folder:
        path=Path(folder)/'native.sqlite3'
        with sqlite3.connect(path) as db:
            fixture.original._initialize(db)
            for case in before:
                db.execute('INSERT INTO review VALUES(?,?,?)',(case['id'],int(case['status']=='open'),json.dumps(case)))
        fixture.original.tick(path,bundle,market,{'warning':packet['selections']['early1000dec'],
            'confirmed':packet['selections']['normal1000dec']},packet['quotes'],sample['now'])
        with sqlite3.connect(path) as db:
            return [json.loads(x[0]) for x in db.execute('SELECT payload FROM review ORDER BY id')]


def offline(event,args):
    if event.startswith('socket.') or event in ('subprocess.Popen','os.system'):
        raise AssertionError('Unexpected external I/O')


if __name__=='__main__':
    sys.addaudithook(offline)
    request=json.load(sys.stdin)
    if request['action']=='inputs':result=packet(request['offset'])
    elif request['action']=='reference':result=reference(request['before'],request['packet'])
    elif request['action']=='plan':result=model.plan_slot(request['snapshot'],request['observationJson'])
    else:raise ValueError('test action')
    print(json.dumps(result,sort_keys=True,allow_nan=False))
