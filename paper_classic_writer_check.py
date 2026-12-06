"""Offline acceptance on the owning machine. Uses only a temporary ledger."""
import concurrent.futures
import json
import math
import socket
import sqlite3
import sys
import tempfile
from datetime import datetime, timezone
from pathlib import Path

import paper_classic_writer as writer
from test_paper_entry_pipeline import EntryPipelineTests

def offline(event,args):
    if event=='socket.connect' or event=='socket.getaddrinfo':
        raise AssertionError('network in isolated rehearsal')


def send(args):
    path,obs,proof=args
    return writer.book(path,obs,proof,lambda:obs['now'])


def sample(now,price,bid,ask):
    frames={}
    for name,minutes in {'1m':1,'5m':5,'15m':15,'30m':30,'1h':60,'4h':240}.items():
        step=minutes*60000
        end=now//step*step
        frames[name]=[dict(openTime=end-(240-i)*step,open=4100-i*.1,high=4104-i*.1,low=4096-i*.1,
                            close=4100-i*.1+math.sin(i/8),isOpen=False,instrument='XAU/USD') for i in range(240)]
    for row,p in zip(frames['5m'][-3:],(4076,4076.1,4075.5)):
        row.update(open=p+2,close=p,high=p+4,low=p-4)
    at=datetime.fromtimestamp(now/1000,timezone.utc).isoformat()
    q,_=EntryPipelineTests().fixture()
    for key in ('bidAt','askAt','quoteAt','checkedAt'): q[key]=at
    q.update(bid=bid,ask=ask,price=ask)
    for c in q['conditions'].values(): c.update(at=at,reviewedAt=at,dateText='07.12.2026')
    q['leverageCalculation']['inputs'].update(basisAt=at,fxDataAt=at,fxEffectiveAt=at,basisPriceUsd=price)
    return dict(now=now,bundle=dict(spots=dict(xaus=price,is_genuine_xauusd_spot=True,spot_price_as_of=at),
               history=dict(bars_by_tf=frames)),quotes={q['isin']:q},
               products=[dict(isin=q['isin'],name='SG Gold BEST SHORT',productDirection='SHORT')])


def check(proof):
    sys.addaudithook(offline)
    now=1796634000000
    with tempfile.TemporaryDirectory() as temp:
        path=Path(temp)/'isolated.sqlite3'
        entry=sample(now,4072,9.9,10.)
        with concurrent.futures.ThreadPoolExecutor(2) as pool:
            receipts=list(pool.map(send,[(path,entry,proof)]*2))
        assert sorted(x['status'] for x in receipts)==['booked','duplicate']
        assert all(x['active'] for x in receipts[0]['accounts'].values())
        try: send((path,dict(entry,products=[]),proof))
        except ValueError as e: assert 'conflicting' in str(e)
        else: raise AssertionError('conflicting input accepted')
        t=now+30000
        exit_sample=sample(t,4150,9.5,9.6)
        try: send((path,exit_sample,proof.replace('baseline','adx25')))
        except Exception: pass
        else: raise AssertionError('altered rule accepted')
        closed=send((path,exit_sample,proof))
        expected=[772.00275,965.376,2899.1085,4832.841]
        for p,amount in zip(writer.CAPITAL,expected):
            acc=closed['accounts'][p]
            assert acc['active'] is None and abs(acc['cash']-amount)<1e-8 and acc['cash']==acc['equity']
        assert send((path,exit_sample,proof))['status']=='duplicate'
        with sqlite3.connect(path) as db:
            assert db.execute('SELECT count(*) FROM receipts').fetchone()[0]==2
        return dict(competingCalls=2,acceptedPurchases=1,acceptedSales=1,duplicatePurchases=1,
                    duplicatesAfterRestart=1,conflictingInputRejected=True,alteredRuleRejected=True,
                    closingBalances=expected,network='denied',productionWrites=0)


if __name__=='__main__':
    print(json.dumps(check(Path(sys.argv[1]).read_text())))
