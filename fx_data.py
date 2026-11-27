"""Dated FX failover for indicative calculations; never re-date observations."""
import copy
import math
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone

PRIMARY = 'https://api.exchangerate.dev/'
BACKUP = 'https://biquote.io/'
MAX_AGE = 300
_standby_lock = threading.Lock()
_warm_lock = threading.Lock()
_standby = None
_standby_attempted = float('-inf')


# Separate, bounded research-only cache. Never read by legacy combined FX gates.
_research_pairs = {}
_research_pair_lock = threading.Lock()


def remember_research_pair(currency, rate, original_at, provider, now):
    if currency not in ('EUR', 'CHF') or provider not in ('biquote', 'exchangerate.dev'):
        return
    if type(rate) not in (int, float) or not math.isfinite(rate) or rate <= 0:
        return
    at = stamp(original_at)
    if not 0 <= (now-at).total_seconds() <= 60:
        return
    with _research_pair_lock:
        previous = _research_pairs.get(currency)
        if previous is None or at >= stamp(previous['fetchedAt']):
            _research_pairs[currency] = dict(rate=rate, fetchedAt=at.isoformat(),
                source=provider, researchOnly=True, tradeApproved=False)


def research_pair_snapshot(now=None):
    now = now or datetime.now(timezone.utc)
    with _research_pair_lock:
        return {ccy:copy.deepcopy(row) for ccy,row in _research_pairs.items()
                if 0 <= (now-stamp(row['fetchedAt'])).total_seconds() <= 60}


def remember_primary_pairs(payload, now):
    # Retain the conservative shared provider timestamp, never assume it is
    # a per-pair clock. One absent/invalid currency cannot erase the other.
    if (payload.get('result') != 'success' or payload.get('base') != 'USD'
            or payload.get('source') != 'live' or payload.get('market_session') != 'open'):
        return
    for ccy in ('EUR', 'CHF'):
        try:
            if payload['sources'][ccy] != 'live':
                continue
            rate = payload['rates'][ccy]
            if isinstance(rate, bool):
                continue
            clocks = [stamp(payload['data_updated_at']), stamp(payload['effective_at'][ccy])]
            if not all(0 <= (now-t).total_seconds() <= 60 for t in clocks):
                continue
            at = min(clocks)
            remember_research_pair(ccy, float(rate), at.isoformat(), 'exchangerate.dev', now)
        except (KeyError, ValueError, TypeError, OverflowError):
            continue


def warm_backup():
    """Keep an independent dated FX candidate ready even while primary works."""
    global _standby, _standby_attempted
    # Network refresh must not hide an already fresh standby from readers.
    # Keep single-flight HTTP separate from the short cache publication lock.
    if not _warm_lock.acquire(blocking=False):
        return None
    try:
        if time.monotonic()-_standby_attempted >= 30:
            _standby_attempted = time.monotonic()
            from product_quotes import issuer_json
            candidate = backup(issuer_json)
            with _standby_lock:
                if (_standby is None or stamp(candidate['data_updated_at']) >=
                        stamp(_standby['data_updated_at'])):
                    _standby = candidate
        with _standby_lock:
            return copy.deepcopy(_standby)
    finally:
        _warm_lock.release()


def peek_backup(now=None):
    if not _standby_lock.acquire(blocking=False):
        return None
    try:
        if _standby and age(_standby, now or datetime.now(timezone.utc)) <= 90:
            return copy.deepcopy(_standby)
        return None
    except (ValueError, KeyError, TypeError, OverflowError):
        return None
    finally:
        _standby_lock.release()


def stamp(value):
    if not isinstance(value, str):
        raise ValueError('FX-Quellenzeit fehlt')
    t = datetime.fromisoformat(value.replace('Z', '+00:00'))
    if t.tzinfo is None:
        raise ValueError('FX-Zeitzone fehlt')
    return t


def age(payload, now):
    if payload.get('result') != 'success' or payload.get('base') != 'USD':
        raise ValueError('FX-Basis nicht bestätigt')
    times = [stamp(payload['data_updated_at'])]
    for currency in ('EUR', 'CHF'):
        value = payload['rates'][currency]
        if isinstance(value, bool) or not math.isfinite(float(value)) or float(value) <= 0:
            raise ValueError('FX-Wert ungültig')
        times.append(stamp(payload['effective_at'][currency]))
    ages = [(now-t).total_seconds() for t in times]
    if min(ages) < 0:
        raise ValueError('FX-Quellenzeit zukünftig')
    return max(ages)


def parse_tick(data, symbol, now):
    if data.get('symbol') != symbol or data.get('stale') is not False or data.get('marketState') != 'open':
        raise ValueError('FX-Backup nicht aktuell oder falsches Währungspaar')
    bid, ask = data['bid'], data['ask']
    if any(isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(v) for v in (bid, ask)) or not 0 < bid <= ask:
        raise ValueError('FX-Backup Geld/Brief ungültig')
    # lastQuoteAt is the observation, not the response timestamp.
    at = stamp(data['lastQuoteAt'])
    if not 0 <= (now-at).total_seconds() <= MAX_AGE:
        raise ValueError('FX-Backup Quellenzeit veraltet')
    mid = (bid+ask)/2
    return (1/mid if symbol == 'EURUSD' else mid), at.isoformat()


def backup(fetch, now=None):
    def one(symbol):
        data = fetch(BACKUP+'api/'+symbol, BACKUP, timeout=8)
        received = now or datetime.now(timezone.utc)
        rate, at = parse_tick(data, symbol, received)
        remember_research_pair('EUR' if symbol == 'EURUSD' else 'CHF',
                               rate, at, 'biquote', received)
        return rate, at
    with ThreadPoolExecutor(max_workers=2) as pool:
        # map() can cancel a queued second task when the first result raises.
        # Both existing pair requests must finish independently so a valid
        # observation survives in the isolated research cache.
        tasks = [pool.submit(one, symbol) for symbol in ('EURUSD', 'USDCHF')]
        results, errors = [], []
        for task in tasks:
            try:
                results.append(task.result())
            except Exception as exc:
                errors.append(exc)
        if errors:
            raise errors[0]  # Combined FX consumers still require both pairs.
        eur, chf = results
    if abs((stamp(eur[1])-stamp(chf[1])).total_seconds()) > 90:
        raise ValueError('FX-Backup Währungskurse zeitlich abweichend')
    oldest = min(stamp(eur[1]), stamp(chf[1])).isoformat()
    return dict(result='success', base='USD', rates=dict(EUR=eur[0], CHF=chf[0]),
                effective_at=dict(EUR=eur[1], CHF=chf[1]), data_updated_at=oldest,
                source='live', sources=dict(EUR='live', CHF='live'), market_session='open',
                provider='biquote · datierte Broker-FX-Mittelkurse', backupActive=True,
                indicative=True, notice='Indikative Umrechnung; kein ausführbarer Produktkurs.')


def fetch_rates(fetch, previous=None, now=None):
    # Validate against receipt time: a tick arriving during HTTP must not be
    # rejected as future merely because the request began earlier.
    clock = lambda: now or datetime.now(timezone.utc)
    candidates, errors = [], []
    try:
        primary = fetch(PRIMARY+'v1/latest/USD?symbols=EUR,CHF', PRIMARY, timeout=4)
        primary = dict(primary, provider='exchangerate.dev · USD/EUR und USD/CHF')
        remember_primary_pairs(primary, clock())
        a = age(primary, clock())
        candidates.append((a, primary))
        if a <= 90 and primary.get('source') == 'live' and primary.get('market_session') == 'open' and all(primary.get('sources', {}).get(c) == 'live' for c in ('EUR', 'CHF')):
            # The planning model requires <=60s original FX age. Retain the
            # 90s display tolerance but prefer an already warm, demonstrably
            # fresh standby if the primary cannot satisfy that stricter model.
            if a > 60:
                standby = peek_backup(clock())
                if standby is not None and age(standby, clock()) <= 60:
                    return standby
            return primary
        errors.append('Hauptquelle: Quellenalter '+str(round(a))+' s')
    except (OSError, ValueError, KeyError, TypeError, OverflowError) as exc:
        errors.append('Hauptquelle: '+type(exc).__name__)
    try:
        alternative = peek_backup(clock()) or backup(fetch, now)
        candidates.append((age(alternative, clock()), alternative))
    except (OSError, ValueError, KeyError, TypeError, OverflowError) as exc:
        errors.append('Backup: '+str(exc))
    if previous:
        try:
            candidates.append((age(previous, clock()), copy.deepcopy(previous)))
        except (ValueError, KeyError, TypeError, OverflowError):
            pass
    if not candidates:
        raise ValueError('FX-Abruf nicht verfügbar · '+' · '.join(errors))
    def quality(candidate):
        seconds, data = candidate
        live = (data.get('market_session') == 'open'
                and all(data.get('sources', {}).get(c) == 'live' for c in ('EUR', 'CHF')))
        return (not (live and seconds <= 90), seconds)
    selected = copy.deepcopy(min(candidates, key=quality)[1])
    selected['fetchDiagnostics'] = errors
    return selected
