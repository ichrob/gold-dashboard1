"""Offline subprocess for the workerd integration test only. All prices are synthetic."""
import hashlib
import json
import os
import sys
from datetime import datetime, timezone
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[2]))
import paper_classic_cloudflare as model
import paper_classic_repeat_rehearsal as rehearsal

def offline(event,args):
    if event.startswith('socket.') or event in ('subprocess.Popen','os.system'):
        raise AssertionError('Unexpected external I/O')
sys.addaudithook(offline)
orig=model.original
enc=orig.encoded

def observation(stage,previous):
    now,market,selection,quotes=rehearsal.observation('exit' if stage>=2 else 'entry')
    now=rehearsal.CLOCK+stage*30000
    if stage in (1,2): quotes={}
    for q in quotes.values():
        for k in ('bidAt','askAt','quoteAt'):q[k]=now
    market['dataAt']=now
    version='entry-filter-v2-guarded:baseline'
    market['learningPolicy']=version
    if stage==0 and os.environ.get('BOB_TEST_ALL_SIGNALS')=='1':
        sig=(now//300000-1)*300000
        market.update(earlyWarning=dict(version='early-warning-v2',available=True,comparisonOnly=True,affectsApproval=False,
             state='active',direction='LONG',signalBarAt=sig,expiresAt=now+120000),warningPaperPlan=market['plan'],
             paperTwoCandleEntry=dict(version='two-closed-5m-paper-v1',source='two-candle-5m-paper-v1',paperOnly=True,comparisonOnly=True,
                 realOrders=False,liveRulesChanged=False,entryApproved=False,productApproved=False,status='ready',direction='LONG',
                 barAt=sig,sourceAt=now,plan=dict(market['plan'],source='two-candle-5m-paper-v1',paperOnly=True,experimental=True)),
             dmi={'frames':{'15m':{'available':True,'direction':'LONG'},'1h':{'available':True,'direction':'LONG'}}})
    rows,revisions={},{}
    for tf,n in {'1m':1,'5m':5,'15m':15,'30m':30,'1h':60,'4h':240}.items():
        step=n*60000
        rows[tf]=[enc(dict(openTime=(now//step-200+i)*step,open=4000,close=4000,low=3998,high=4001,
            source='biquote · XAU/USD Broker/MT5',instrument='XAU/USD',isOpen=False,providerIsOpen=False)) for i in range(200)]
        revisions[tf]=dict(revision=stage+1,digest=hashlib.sha256(('['+','.join(rows[tf])+']').encode()).hexdigest())
    spots=dict(is_genuine_xauusd_spot=True,xaus_is_spot=True,xaus=market['price'],spot_price_as_of=datetime.fromtimestamp(now/1000,timezone.utc).isoformat())
    sample=dict(now=now,spots=spots,classicPolicy=dict(version=version,sourceDigest='2337776158b70c355fe7093c750988eb34f7f8d0c0a80a92b980254993fc341b',
                issuedAt=now,expiresAt=now+120000),classicInputStatus='policy-confirmed',classicMarket=market,revisions=revisions,
                monitoring={p:market for p,x in previous.items() if x['control']['activeCase']},barRows=rows)
    return dict(sample=sample,selections={p:selection for p in orig.ACTIVE_PROFILES},quotes=quotes)

def reference(before,packet):
    # Full distinct native SQLite ledgers retain closed history across all steps.
    result={}
    m=packet['sample']; now=m['now']
    bundle=dict(spots=m['spots'],history=dict(bars_by_tf={k:list(map(json.loads,v)) for k,v in m['barRows'].items()}))
    for p,prior in before.items():
        db=rehearsal.LocalLedger(prior)
        try:
            ctl=prior['control']
            market=m['monitoring'][p] if ctl['activeCase'] else orig.account_market(p,m['classicMarket'],now)
            rules=dict(orig.profiles.POLICIES[p],start_at=ctl['startAt'],campaign_end=ctl['endAt'],campaign_id=model.CAMPAIGN)
            orig.simulation.run_once(db,bundle,market,packet['selections'][p],packet['quotes'],now,rules)
            result[p]=db.snapshot()
        finally:db.db.close()
    return result

if __name__=='__main__':
    req=json.load(sys.stdin); action=req['action']
    if action=='inputs':out=observation(req['stage'],req['before'])
    elif action=='plan':out=model.plan_slot(req['snapshot'],req['observationJson'])
    elif action=='reference':out=reference(req['before'],req['packet'])
    else:raise ValueError('unknown test action')
    print(enc(out))
