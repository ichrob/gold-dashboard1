"""Foreground, one-cycle Samsung entry point. All balances stay in private SQLite."""
import hashlib
import json
import os
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from pathlib import Path
from urllib.parse import urlsplit
from urllib.request import Request, urlopen

import paper_classic_writer as writer
from product_quotes import get_issuer_quote, valid_isin

PROVIDERS={'biquote.io','xaus.com','api.gold-api.com','derivate.bnpparibas.com','www.sg-zertifikate.de'}
PROOF='2337776158b70c355fe7093c750988eb34f7f8d0c0a80a92b980254993fc341b'


def guard(event,args):
    if event=='urllib.Request':
        target=urlsplit(args[0])
        if target.scheme!='https' or target.hostname not in PROVIDERS or target.port not in (None,443):
            raise PermissionError('outside approved public sources')
    if event=='socket.getaddrinfo' and args[0] not in PROVIDERS:
        raise PermissionError('outside approved public sources')


def get(url):
    with urlopen(Request(url,headers={'Accept':'application/json','User-Agent':'Bob Paper / private simulation'}),timeout=5) as res:
        raw=res.read(700001)
        if len(raw)>700000: raise ValueError('oversized source')
        return json.loads(raw)


def bars(tf):
    from technical_candles import MINUTES, normalize
    now=time.time()
    slot=int(now//(60*MINUTES[tf]))
    cache=writer.ROOT/('closed-'+tf+'.json')
    if cache.exists():
        prior=json.loads(cache.read_text())
        if prior['slot']==slot: return prior['rows']
    rows=normalize(get('https://biquote.io/api/XAUUSD/ohlc?interval='+tf+'&limit=241'),tf)
    rows=[row for row in rows if not row['isOpen']][-240:]
    if len(rows)<200 or rows[-1]['openTime']!=(slot-1)*MINUTES[tf]*60000:
        raise ValueError('incomplete '+tf+' candles')
    tmp=cache.with_suffix('.'+str(os.getpid())+'.tmp')
    tmp.write_text(json.dumps(dict(slot=slot,rows=rows),separators=(',',':')))
    os.replace(tmp,cache)
    return rows


def fresh_spot():
    for primary,url in [(True,'https://xaus.com/api/v1/spot?compact=1&currency=USD&unit=oz'),
                        (False,'https://api.gold-api.com/price/XAU')]:
        try:
            data=get(url)
            cmd="import {parsePaperSpot,parseBackupSpot} from './ops/candle-analysis/paper-input.mjs';import fs from 'node:fs';let x=JSON.parse(fs.readFileSync(0,'utf8'));console.log(JSON.stringify((x.primary?parsePaperSpot:parseBackupSpot)(x.data,Date.now())));"
            import subprocess
            out=subprocess.run(['node','--input-type=module','-e',cmd],input=json.dumps(dict(primary=primary,data=data)),
                text=True,capture_output=True,check=True,cwd=Path(__file__).parent,timeout=5)
            return json.loads(out.stdout)
        except Exception:
            if not primary: raise ValueError('both spot sources unavailable') from None


def live():
    now=int(time.time()*1000)
    if (now<writer.EARLIEST or writer.simulation.background_push.degiro_session(now)!='trading' or
            not writer.trading_date(datetime.fromtimestamp(now/1000,writer.ZONE).date())):
        return {'status':'outside-session'}
    root=writer.ROOT
    proof=(root/'policy.json').read_text().strip()
    if hashlib.sha256(proof.encode()).hexdigest()!=PROOF: raise ValueError('original rule not verified')
    products=json.loads((root/'products.json').read_text())['products']
    if not 1<=len(products)<=12: raise ValueError('invalid source list')
    identifiers={p['isin'] for p in products if valid_isin(p.get('isin'))}
    # A changed product list must not remove the quote needed to close an open position.
    dbpath=root/'ledger.sqlite3'
    if not dbpath.is_file():
        raise RuntimeError('registered ledger absent; restore required')
    if dbpath.exists():
        import sqlite3
        with sqlite3.connect('file:'+str(dbpath)+'?mode=ro',uri=True) as db:
            if db.execute('SELECT cohort,owner FROM writer_identity').fetchall()!=[(writer.COHORT,(root/'owner').read_text().strip())]:
                raise RuntimeError('wrong registered ledger')
            for p in writer.CAPITAL:
                table=writer.profiles.names(p)['bob_paper_cases']
                if db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name=?",(table,)).fetchone():
                    for (raw,) in db.execute(f'SELECT payload FROM {table} WHERE closed_at IS NULL'):
                        identifiers.add(json.loads(raw)['product']['isin'])
    if not identifiers: raise ValueError('no verified product list')
    from technical_candles import MINUTES
    with ThreadPoolExecutor(max_workers=3) as pool:
        frames=dict(zip(MINUTES,pool.map(bars,MINUTES)))
        quotes=dict(zip(identifiers,pool.map(get_issuer_quote,identifiers)))
    spot=fresh_spot()
    if not any(q.get('found') and q.get('productVerified') and q.get('bid') and q.get('ask') for q in quotes.values()):
        raise ValueError('no confirmed two-sided issuer quote')
    observation=dict(now=int(time.time()*1000),bundle={'spots':spot,'history':{'bars_by_tf':frames}},
                     products=products,quotes=quotes)
    return writer.book(dbpath,observation,proof,lambda:int(time.time()*1000))


if __name__=='__main__':
    import fcntl
    os.umask(0o077)
    writer.ROOT.mkdir(mode=0o700,parents=True,exist_ok=True)
    sys.addaudithook(guard)
    with (writer.ROOT/'writer.lock').open('a') as lock:
        try: fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
        except BlockingIOError:
            print('writer already running')
            sys.exit(0)
        print(json.dumps(live(),separators=(',',':')))
