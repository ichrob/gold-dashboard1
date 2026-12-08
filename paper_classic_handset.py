"""Foreground, one-cycle Samsung entry point. All balances stay in private SQLite."""
import hashlib
import json
import math
import os
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from pathlib import Path
from urllib.error import HTTPError, URLError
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


def valid_history(rows, step):
    if not isinstance(rows, list) or len(rows) > 240:
        return False
    previous = 0
    for row in rows:
        if not isinstance(row, dict):
            return False
        at = row.get('openTime')
        prices = [row.get(k) for k in ('open', 'high', 'low', 'close')]
        if (type(at) is not int or at <= previous or at % step
                or row.get('source') != 'biquote · XAU/USD Broker/MT5'
                or row.get('instrument') != 'XAU/USD' or row.get('isOpen') is not False
                or row.get('providerIsOpen') is not False or row.get('estimated')
                or any(type(v) not in (float, int) or not math.isfinite(v) or v <= 0 for v in prices)):
            return False
        o, h, low, c = prices
        if low > min(o, c) or h < max(o, c):
            return False
        previous = at
    return True


def extend_history(current, previous):
    # Only extend backwards. Corrections and gaps within the current window
    # always come directly from the provider.
    if not current or not previous:
        return current
    first = current[0]['openTime']
    previous_by_time = {r['openTime']: r for r in previous}
    if first not in previous_by_time:
        return current
    matching = sum(previous_by_time.get(row['openTime']) == row for row in current)
    if matching < 2:
        return current
    return ([r for r in previous if r['openTime'] < first] + current)[-240:]


def bars(tf):
    from technical_candles import MINUTES, normalize
    now = time.time()
    step = 60000 * MINUTES[tf]
    slot = int(now * 1000) // step
    expected = (slot - 1) * step
    cache = writer.ROOT / ('closed-' + tf + '.json')
    prior = json.loads(cache.read_text()) if cache.exists() else {}
    previous = prior.get('rows', [])
    if not valid_history(previous, step):
        previous = []
    if prior.get('slot') == slot and len(previous) >= 200 and previous[-1]['openTime'] == expected:
        return previous
    raw = get('https://biquote.io/api/XAUUSD/ohlc?interval=' + tf + '&limit=241')
    current = [row for row in normalize(raw, tf, now) if not row['isOpen']][-240:]
    if not current or current[-1]['openTime'] != expected:
        raise ValueError('incomplete ' + tf + ' candles')
    rows = extend_history(current, previous) if len(current) < 240 else current
    if len(rows) < 200:
        seed = writer.ROOT / ('history-' + tf + '.json')
        if seed.is_file():
            snapshot = json.loads(seed.read_text())
            if snapshot.get('sourceKey') == 'biquote/' + tf and valid_history(snapshot.get('rows'), step):
                rows = extend_history(rows, snapshot['rows'])
    if len(rows) < 200:
        raise ValueError('insufficient overlapping original ' + tf + ' history')
    tmp = cache.with_suffix('.' + str(os.getpid()) + '.tmp')
    tmp.write_text(json.dumps(dict(slot=slot, rows=rows), separators=(',', ':')))
    os.replace(tmp, cache)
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


def collect_issuer_quote(isin):
    try:
        return get_issuer_quote(isin)
    except HTTPError as exc:
        if exc.code not in (408, 429, 500, 502, 503, 504):
            raise
        code = 'ISSUER_HTTP_TEMPORARY'
    except URLError as exc:
        if not isinstance(exc.reason, TimeoutError):
            raise
        code = 'ISSUER_TIMEOUT'
    except TimeoutError:
        code = 'ISSUER_TIMEOUT'
    return dict(isin=isin, found=False, eligible=False, fresh=False,
                productVerified=False, sourceFailure=True, quoteFailureCode=code)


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
            for p in writer.ACTIVE_PROFILES:
                table=writer.profiles.names(p)['bob_paper_cases']
                if db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name=?",(table,)).fetchone():
                    for (raw,) in db.execute(f'SELECT payload FROM {table} WHERE closed_at IS NULL'):
                        identifiers.add(json.loads(raw)['product']['isin'])
    if not identifiers: raise ValueError('no verified product list')
    from technical_candles import MINUTES
    with ThreadPoolExecutor(max_workers=3) as pool:
        frames=dict(zip(MINUTES,pool.map(bars,MINUTES)))
        quotes=dict(zip(identifiers,pool.map(collect_issuer_quote,identifiers)))
    spot=fresh_spot()
    # Product gaps must reach the original signal and per-profile gates. In
    # particular a neutral observation, or the gold stop of an existing case,
    # is still meaningful without a priceable product. run_once remains the
    # sole authority for entry/KO/quote checks and deferred settlement.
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

