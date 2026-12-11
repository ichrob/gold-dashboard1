"""Shared Investing.com XAU/USD page: previous close and strictly checked standby spot."""
import json
import math
import re
import threading
import time
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo
from urllib.request import Request, urlopen
import background_push

URL = 'https://de.investing.com/currencies/xau-usd'
_lock = threading.Lock()
_thread = None
_reference = None
_successful_at = None
_spot_quote = None
_last_standby_demand = float("-inf")


class SourceStale(ValueError):
    """The verified source is temporarily quiet, not malformed."""


def positive(value):
    return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value) and value > 0


def parse(body, now=None):
    now = time.time() if now is None else now
    match = re.search(r'<script\b[^>]*\bid="__NEXT_DATA__"[^>]*>(.*?)</script>', body, re.S)
    if not match:
        raise ValueError('Spot-Vortagesschluss fehlt')
    instrument = json.loads(match[1])['props']['pageProps']['state']['currencyStore']['instrument']
    base, quote = instrument['base'], instrument['price']
    if (str(base['id']) != '68' or base['path'] != '/currencies/xau-usd'
            or base['isCfd'] is not False or base['type'] != 'currency'
            or instrument['name']['shortName'] != 'XAU/USD'
            or instrument['isFuture'] is not False or quote['currency'] != 'USD'):
        raise ValueError('Spot-Identität nicht bestätigt')
    raw = str(quote['lastUpdateTime'])
    if not re.fullmatch(r'\d{13}', raw):
        raise ValueError('Spot-Quellenzeit fehlt')
    at = int(raw)/1000
    if not positive(quote.get('lastClose')) or at > now:
        raise ValueError('Spot-Vergleichskurs oder Quellenzeit ungültig')
    if now-at > 300:
        raise SourceStale('Spot-Quelle liefert vorübergehend keinen aktuellen Stand')
    result = dict(previousClose=quote['lastClose'], observedAt=at,
                  source='Investing.com · XAU/USD', sourceUrl=URL)
    # The previous-close observation alone does not establish a live quote.
    # Admit only the identified currency instrument's original LAST price,
    # explicitly open and non-delayed, never its previous close or CFD.
    if (positive(quote.get('last')) and base.get('isOpen') is True
            and quote.get('isDelayed') is False and 0 <= now-at <= 60):
        result['spotQuote'] = dict(price=quote['last'],
            at=datetime.fromtimestamp(at, timezone.utc).isoformat(),
            source='Investing.com · XAU/USD Spot', sourceUrl=URL,
            underlying='XAU/USD', instrument='XAU/USD', observed=True,
            proxyKind='investing-spot')
    return result


def refresh():
    global _successful_at
    global _reference, _spot_quote
    request = Request(URL+'?_bob_ts='+str(int(time.time()//30)), headers={'User-Agent':'Mozilla/5.0 (Bob spot change)', 'Cache-Control':'no-cache'})
    with urlopen(request, timeout=6) as response:
        if response.url.split('?',1)[0] != URL:
            raise ValueError('Unerwartete Spot-Weiterleitung')
        body = response.read(2000001)
        if len(body)>2000000:
            raise ValueError('Spot-Seite zu groß')
        reference = parse(body.decode('utf-8'))
    spot = reference.pop("spotQuote", None)
    with _lock:
        if _reference and reference['observedAt'] < _reference['observedAt']:
            raise ValueError('Spot-Vergleichszeit rückläufig')
        if (spot and _spot_quote and
                (spot['at'] < _spot_quote['at'] or
                 (spot['at'] == _spot_quote['at'] and spot['price'] != _spot_quote['price']))):
            _spot_quote = None
            raise ValueError('Investing spot clock regressed or conflicts')
        _reference = reference
        _spot_quote = spot
        _successful_at = time.time()
    print('BOB_SPOT_STANDBY state='+('verified' if spot else 'not-admitted'), flush=True)
    print('BOB_SPOT_CHANGE reference_checked source_at='+datetime.fromtimestamp(reference['observedAt'],timezone.utc).isoformat()+' previous_close='+str(reference['previousClose']), flush=True)


def peek_spot(now=None):
    """Read the existing worker's verified spot, with no extra network request."""
    global _last_standby_demand
    now = time.time() if now is None else now
    _last_standby_demand = time.monotonic()
    with _lock:
        quote = dict(_spot_quote) if _spot_quote else None
    if quote and 0 <= now-datetime.fromisoformat(quote['at']).timestamp() <= 60:
        return quote
    return None


def standby_demand_active():
    return time.monotonic()-_last_standby_demand <= 90


def change(price, at, now=None):
    """Calculate from Bob's exact displayed spot; never replace that quote."""
    now = time.time() if now is None else now
    with _lock:
        reference = dict(_reference) if _reference else None
    if not reference or not positive(price):
        return None
    try:
        quote_at = datetime.fromisoformat(at.replace('Z','+00:00'))
        ref_at = datetime.fromtimestamp(reference['observedAt'],timezone.utc)
        if quote_at.tzinfo is None or not 0 <= now-quote_at.timestamp() <= 120 or not 0 <= now-ref_at.timestamp() <= 300:
            return None
        # Never carry a previous-close basis across the NY FX day boundary.
        ny = ZoneInfo('America/New_York')
        if (quote_at.astimezone(ny)-timedelta(hours=17)).date() != (ref_at.astimezone(ny)-timedelta(hours=17)).date():
            return None
        return dict(changePct=(price/reference['previousClose']-1)*100,
                    changeLabel='zum Spot-Vortagesschluss (Investing.com)', **reference)
    except (ValueError, TypeError, AttributeError):
        return None


def _run():
    while True:
        remaining=__import__('closed_market_policy').closed_seconds('gold')
        if remaining:
            threading.Event().wait(remaining)
            continue
        started=time.monotonic()
        try:refresh()
        except SourceStale:
            # A verified but unchanged source is expected during provider market
            # pauses. Keep the display unavailable without turning that into a
            # service-error signal; the next scheduled fetch must pass all
            # identity, timestamp and price checks before it is accepted.
            print('BOB_SPOT_CHANGE source_stale', flush=True)
        except Exception as exc:print('BOB_SPOT_CHANGE error='+type(exc).__name__,flush=True)
        interval = 60 if background_push.degiro_session() != 'night' else background_push.degiro_poll_seconds()
        # Reuse the existing worker, not another thread or request path.
        # Only an active primary+first-backup outage needs the 30s cadence.
        if standby_demand_active() and background_push.degiro_session() != 'night':
            interval = 30
        threading.Event().wait(max(1,interval-(time.monotonic()-started)))


def start():
    global _thread
    with _lock:
        if _thread is None or not _thread.is_alive():
            _thread=threading.Thread(target=_run,name='bob-spot-change',daemon=True)
            _thread.start()


def health():
    with _lock:
        return dict(running=bool(_thread and _thread.is_alive()), successfulAt=_successful_at,
                    state='observed' if _successful_at else 'starting')
