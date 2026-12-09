"""Offline subprocess for the workerd integration test only. All prices are synthetic."""
import hashlib
import json
import os
import sys
from datetime import datetime, timezone
from pathlib import Path
from unittest.mock import patch
sys.path.insert(0,str(Path(__file__).resolve().parents[2]))
import paper_classic_cloudflare as model
import paper_classic_repeat_rehearsal as rehearsal

def offline(event,args):
    if event.startswith('socket.') or event in ('subprocess.Popen','os.system'):
        raise AssertionError('Unexpected external I/O')
sys.addaudithook(offline)
orig=model.original
enc=orig.encoded

def observation(stage,previous,clock=None):
    now,market,selection,quotes=rehearsal.observation('exit' if stage>=2 else 'entry')
    now=(rehearsal.CLOCK+stage*30000) if clock is None else clock
    if stage in (1,2): quotes={}
    for q in quotes.values():
        for k in ('bidAt','askAt','quoteAt'):q[k]=now
    market['dataAt']=now
    if clock is not None:
        market['analysisBarAt']=(now//300000-1)*300000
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
    kind=os.environ.get('BOB_TEST_QUOTE_KIND','issuer')
    if kind not in ('issuer','backup','chf'):raise ValueError('unknown synthetic quote kind')
    if kind!='issuer':
        at=datetime.fromtimestamp(now/1000,timezone.utc).isoformat()
        if kind=='chf':
            sample['issuerFx']=dict(result='success',base='USD',market_session='open',
                sources={'EUR':'live','CHF':'live'},rates={'EUR':.9,'CHF':.8},
                data_updated_at=at,effective_at={'EUR':at,'CHF':at})
            # Swiss DOTS applies the original ISIN checksum validator. This is
            # a fabricated TEST identity with a valid check digit, not a holding.
            selection['choices'][0]['isin']='DE000TEST009'
            for q in quotes.values():q['isin']='DE000TEST009'
            quotes={q['isin']:q for q in quotes.values()}
        for q in quotes.values():
            native='CHF' if kind=='chf' else 'EUR'
            pair={k:q[k] for k in ('isin','bid','ask','direction')}
            pair.update(currency=native,bidAt=at,askAt=at,quoteAt=at,delayed=False,
                marketOpen=True,priceKind='market-observation',isExecutableQuote=False,degiroExecutable=False)
            if kind=='backup':
                pair.update(source='comdirect · SG LiveTrading',venue='LT Societe Generale')
                q['secondaryQuote']=pair
            else:
                pair.update(source='Swissquote · Swiss DOTS',venue='Swiss DOTS',
                    sourceUrl='https://www.swissquote.ch/trading-platform/#fullQuote/'+q['isin']+'/672_CHF')
                q['thirdQuote']=pair
            q.update(found=False,currency=native,isExecutableQuote=False)
            q['metadata'].update(currency=native,issuerExchangeCode='CBSW' if kind=='chf' else 'CBDE',direction='LONG')
            # A valid backup must work even when the primary provider has no
            # pair. The original clocks remain for the separate KO validator.
            q.pop('bid');q.pop('ask')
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
    if action=='inputs':out=observation(req['stage'],req['before'],req.get('now'))
    elif action=='selection-inputs':
        # Exercise the exact isolated package, not a pre-assembled selector
        # response. The fixture may never acquire product or market data.
        sys.path.insert(0,os.environ["BOB_TEST_CLASSIC_PACKAGE"])
        from classic_private_plan import selection_inputs
        out=selection_inputs(req['data'])
    elif action=='guarded-plan':
        sys.path.insert(0,os.environ["BOB_TEST_CLASSIC_PACKAGE"])
        from classic_private_plan import plan
        out=plan(req['snapshot'],req['observationJson'])
    elif action in ('plan','reference'):
        packet=json.loads(req['observationJson']) if action=='plan' else req['packet']
        def fx(kind):
            if kind!='fx' or not isinstance(packet['sample'].get('issuerFx'),dict):
                raise ValueError('dated fixture FX unavailable')
            return packet['sample']['issuerFx']
        # CPython references consume the very same supplied FX originals as
        # the isolated worker. No live market_input may run in this fixture.
        with patch('sg_quotes.market_input',side_effect=fx):
            out=(model.plan_slot(req['snapshot'],req['observationJson']) if action=='plan'
                 else reference(req['before'],req['packet']))
    else:raise ValueError('unknown test action')
    print(enc(out))
