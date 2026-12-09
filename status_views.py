"""Owner-only, demand-filled D1 report views. No polling of idle reports."""
import hashlib
import json
import os
import threading
import time
from concurrent.futures import Future
from datetime import datetime, timezone
from urllib.error import URLError
from urllib.parse import parse_qs, urlencode
from urllib.request import Request, build_opener

from bob_auth import NoRedirect
import owner_cloudflare_config

URL = 'https://bob-source-state.robsimon.workers.dev/v1/status-views'
TTL = {'product-audit':60, 'storage-health':300, 'android-diagnostic-status':30,
       'android-read-status':60, 'research-status':300, 'push-delivery-history':60,
       'comparison-status':120, 'risk-paper':30, 'simulation-status':30,
       'signal-history':30, 'trade-status':15, 'candidate-proofs':60,
       'monitor-status':30, 'diagnostics':30}
WRITES = {
    '/decision-audit/write':('signal-history',),
    '/subscribe':('monitor-status',), '/unsubscribe':('monitor-status',), '/monitor':('monitor-status',),
    '/selection':('product-audit','candidate-proofs'), '/research-enhancement/write':('research-status',),
}
HISTORY = ('signal-history','push-delivery-history')
_changed = {}
_pending = {}
_cache_reads = {}
_lock = threading.Lock()


def history_args(name, query):
    if not query:
        return None
    if name not in HISTORY:
        raise ValueError('Unexpected status filter')
    pairs = parse_qs(query, keep_blank_values=True, strict_parsing=True, max_num_fields=3)
    if any(len(values) != 1 for values in pairs.values()):
        raise ValueError('Duplicate status filter')
    args = {key:values[0] for key,values in pairs.items()}
    if 'offset' in args:
        args['offset'] = int(args['offset'])
    module = __import__('signal_history' if name=='signal-history' else 'push_delivery_history')
    return module.arguments(args)


def rpc(data):
    reading = data.get('op') == 'read'
    ticket = owner_cloudflare_config.begin_read() if reading else None
    try:
        req = Request(URL, data=json.dumps(data,separators=(',',':'),allow_nan=False).encode(),
                      headers={'User-Agent':'Bob-Status-Views/1.0','Content-Type':'application/json',
                               'Authorization':'Bearer '+os.environ['BOB_SOURCE_D1_TOKEN']})
        with build_opener(NoRedirect()).open(req,timeout=6) as response:
            raw = response.read(6000001)
        if len(raw)>6000000:
            raise OSError('Oversize status bundle')
        result = json.loads(raw)
    except Exception:
        if reading:
            owner_cloudflare_config.read_failed(ticket)
        raise
    if reading:
        owner_cloudflare_config.observe_response(ticket, result)
        if isinstance(result, dict):
            result.pop(owner_cloudflare_config.RAW_KEY, None)
    return result


def describe(name, args=None):
    suffix = hashlib.sha256(json.dumps(args,sort_keys=True).encode()).hexdigest() if args else 'default'
    return {'name':name,'key':suffix,'since':max(time.time()-TTL[name],_changed.get(name,0)),
            'filter':args}


def tagged(packet, name):
    at = packet['at']
    return dict(packet['report'], statusSource={'provider':'Cloudflare D1','snapshot':True,
                'stale':False,'maxAgeSeconds':TTL[name],
                'observedAt':datetime.fromtimestamp(at,timezone.utc).isoformat(),
                'ageSeconds':max(0,int(time.time()-at))})


def invalidate(*names):
    now = time.time()
    with _lock:
        _changed.update(dict.fromkeys(names,now))


def _read_packets(descriptions):
    request = {'op':'read','views':descriptions}
    if len(descriptions) != 1:
        return rpc(request)
    view = descriptions[0]
    key = (view['name'], view['key'])
    with _lock:
        future = _cache_reads.get(key)
        owner = future is None
        if owner and len(_cache_reads) < 32:
            future = _cache_reads[key] = Future()
    if future is None:
        return rpc(request)
    if not owner:
        return future.result(timeout=6)
    try:
        packets = rpc(request)
        future.set_result(packets)
        return packets
    except BaseException as exc:
        future.set_exception(exc)
        raise
    finally:
        with _lock:
            del _cache_reads[key]


def lookup(descriptions):
    packets = _read_packets(descriptions)
    return {d['name']:tagged(packets[d['name']],d['name']) for d in descriptions
            if d['name'] in packets and max(d['since'],_changed.get(d['name'],0),time.time()-TTL[d['name']]) <= packets[d['name']]['at'] <= time.time()+1}


def load(name, args, port, token):
    # Names are matched against the fixed route table before making a loopback request.
    if name not in TTL:
        raise ValueError('Unknown report')
    path = {route:'/'+route for route in TTL}[name]+('?' + urlencode(args) if args else '')
    req = Request('http://127.0.0.1:'+str(int(port))+path,
                  headers={'X-Bob-Push-Token':token,'X-Bob-Report-Origin':'1'})
    with build_opener(NoRedirect()).open(req,timeout=25) as response:
        raw = response.read(2000001)
    if len(raw)>2000000:
        raise OSError('Oversize status report')
    return json.loads(raw)


class StatusQueueFull(TimeoutError):
    """All distinct report slots are occupied."""


class StatusWaitTimeout(TimeoutError):
    """A caller timed out waiting for the existing report."""


class StatusOriginTimeout(TimeoutError):
    """The internal HTTP report request timed out."""


def single(name, args, port, token, eligible):
    d = describe(name,args)
    try:
        hit = lookup([d]).get(name)
    except (OSError, ValueError):
        hit = None
    if hit is not None and eligible(name,hit):
        return hit
    key = (name,d['key'])
    with _lock:
        future = _pending.get(key)
        owner = future is None
        if owner:
            if len(_pending)>=32:
                raise StatusQueueFull('Status capacity')
            _pending[key] = future = Future()
    if not owner:
        try:
            result = future.result(timeout=32)
        except TimeoutError as exc:
            if future.done():
                raise
            raise StatusWaitTimeout('Status lookup wait expired') from exc
        if not eligible(name,result):
            raise OSError('Pairing changed')
        return result
    try:
        at = time.time()
        try:
            report = load(name,args,port,token)
        except TimeoutError as exc:
            raise StatusOriginTimeout('Status origin timed out') from exc
        except URLError as exc:
            if isinstance(exc.reason, TimeoutError):
                raise StatusOriginTimeout('Status origin timed out') from exc
            raise
        if not isinstance(report,dict):
            raise OSError('Invalid source report')
        if (not report.get('statusSource',{}).get('snapshot') and
                report.get('status') not in ('unavailable','stale') and _changed.get(name,0)<=at):
            try:
                rpc({'op':'save','name':name,'key':d['key'],'at':at,'report':report})
            except (OSError,ValueError):
                pass  # A successful current source read remains usable during a D1 outage.
        future.set_result(report)
        return report
    except BaseException as exc:
        future.set_exception(exc)
        raise
    finally:
        with _lock:
            _pending.pop(key,None)


def pairing_matches(db, report):
    devices = report.get('devices')
    if not isinstance(devices,list):
        return False
    with db() as conn:
        rows = conn.execute('SELECT left(token_hash,12),revoked,CASE WHEN isfinite(expires_at) THEN expires_at END FROM bob_android_diagnostic_devices ORDER BY created_at DESC LIMIT 20').fetchall()
    return ([(d['deviceId'],d['revoked'],datetime.fromisoformat(d['expiresAt']) if d['expiresAt'] is not None else None) for d in devices]
            == rows and all(expiry is None or expiry.timestamp()>time.time() for _,_,expiry in rows))

