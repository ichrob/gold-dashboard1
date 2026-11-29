"""Daily private report copies and a durable journal inbox in Bob's Cloudflare D1."""
from datetime import datetime, timezone
import json
import os
import threading
import time
from urllib.request import Request, build_opener

from bob_auth import NoRedirect
from simulation_status_window import ZONE

BASE = 'https://bob-source-state.robsimon.workers.dev/v1/window/'
REPORTS = ('product-audit','storage-health','android-diagnostic-status','android-read-status',
           'research-status','push-delivery-history','comparison-status','risk-paper')

# Resolve external input only to predeclared destinations; never interpolate it into a URL.
_REPORT_URLS = {
    'report/product-audit': BASE+'report/product-audit',
    'report/storage-health': BASE+'report/storage-health',
    'report/android-diagnostic-status': BASE+'report/android-diagnostic-status',
    'report/android-read-status': BASE+'report/android-read-status',
    'report/research-status': BASE+'report/research-status',
    'report/push-delivery-history': BASE+'report/push-delivery-history',
    'report/comparison-status': BASE+'report/comparison-status',
    'report/risk-paper': BASE+'report/risk-paper',
}
_JOURNAL_URL = BASE+'journal'


def _endpoint(path, method):
    if path == 'journal' and method in ('GET', 'POST', 'DELETE'):
        return _JOURNAL_URL
    if method in ('GET', 'PUT') and path in _REPORT_URLS:
        return _REPORT_URLS[path]
    raise ValueError('Unsupported Cloudflare window operation')


def daily_start(now):
    local = datetime.fromtimestamp(now, ZONE)
    return local.replace(hour=16, minute=8, second=0, microsecond=0).timestamp()


def active(now):
    return 0 <= now - daily_start(now) < 360 and bool(os.environ.get('BOB_SOURCE_D1_TOKEN'))


def request(path, method='GET', value=None):
    url = _endpoint(path, method)
    data = None if value is None else json.dumps(value, allow_nan=False, separators=(',', ':')).encode()
    req = Request(url, method=method, data=data, headers={
        'User-Agent':'Bob-Report-Window/1.0', 'Content-Type':'application/json',
        'Authorization':'Bearer '+os.environ['BOB_SOURCE_D1_TOKEN']})
    with build_opener(NoRedirect()).open(req,timeout=6) as response:
        if response.status == 204:
            return None
        raw = response.read(2000001)
        if len(raw)>2000000:
            raise ValueError('Oversize Cloudflare report')
        return json.loads(raw)


def read_report(name, now):
    packet = request('report/'+name)
    at = packet['at']
    if not daily_start(now)-300 <= at <= now:
        raise ValueError('Report outside daily window')
    return dict(packet['report'], statusSource={'provider':'Cloudflare D1','snapshot':True,
                'observedAt':datetime.fromtimestamp(at,timezone.utc).isoformat(),'ageSeconds':int(now-at)})


def refresh(name, port):
    # Use the normal authenticated handler, including its admission and projection rules.
    at = time.time()
    if not 35 < daily_start(at)-at <= 300:
        return
    req = Request(f'http://127.0.0.1:{port}/'+name, headers={'X-Bob-Push-Token':os.environ['PUSH_SERVICE_TOKEN'],'X-Bob-Report-Origin':'1'})
    with build_opener(NoRedirect()).open(req, timeout=25) as response:
        raw = response.read(1950001)
    if len(raw)>1950000:
        raise ValueError('Report exceeds window limit')
    report = json.loads(raw)
    if not isinstance(report,dict) or report.get('statusSource',{}).get('snapshot'):
        raise ValueError('Expected live report')
    request('report/'+name,'PUT',{'at':at,'report':report})


def flush(database):
    import diagnostic_history
    rows = request('journal')
    if not rows:
        return False
    if active(time.time()):
        return True
    with database() as conn:
        for row in rows:
            diagnostic_history.write(conn,row['event'],received_at=row['received'])
    request('journal','DELETE',{'ids':[row['event']['id'] for row in rows]})
    return True


def start(port, database):
    if not os.environ.get('BOB_SOURCE_D1_TOKEN'):
        return
    def loop():
        prepared = {}
        retry_at = {}
        next_flush = 0
        while True:
            now = time.time()
            target = daily_start(now)
            for index, name in enumerate(REPORTS):
                if name == 'push-delivery-history':
                    continue
                if 35 < target-now <= 300-index*22 and prepared.get(name) != target and now >= retry_at.get(name,0):
                    try:
                        refresh(name, port)
                        prepared[name] = target
                    except Exception as exc:
                        retry_at[name] = now+30
                        print('BOB_WINDOW report='+name+' error='+type(exc).__name__,flush=True)
                    break
            if active(now):
                next_flush = target+360
            elif now >= next_flush:
                try:
                    next_flush = now+(15 if flush(database) else 1800)
                except Exception as exc:
                    print('BOB_WINDOW journal='+type(exc).__name__,flush=True)
                    next_flush = now+60
            time.sleep(5)
    threading.Thread(target=loop,name='bob-private-window',daemon=True).start()
