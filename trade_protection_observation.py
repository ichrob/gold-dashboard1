"""Read-only profit evidence from existing original product observations.

No extra polling, financial actions, model-stop changes or inferred executions.
A gross peak is NOT a protected or realizable net gain at the broker.
"""
import math
import threading
from datetime import datetime

_LOCK = threading.Lock()
_QUOTES = {}
MAX_AGE_MS = 90000


def positive(v):
    return type(v) in (int, float) and math.isfinite(v) and v > 0


def clock(value):
    if not isinstance(value, str):
        return None
    try:
        at = datetime.fromisoformat(value.replace('Z', '+00:00'))
        return at.timestamp() * 1000 if at.tzinfo else None
    except (ValueError, OverflowError, OSError):
        return None


def identity(product):
    if not isinstance(product, dict):
        return None
    isin, side, currency = (product.get(k) for k in ('isin', 'direction', 'currency'))
    if not isinstance(isin, str) or not isin or side not in ('LONG', 'SHORT') or currency not in ('EUR', 'CHF'):
        return None
    if not all(positive(product.get(k)) for k in ('entry', 'quantity')):
        return None
    return [isin, side, currency, product['entry'], product['quantity']]


def validated_pair(product, raw, now):
    ident = identity(product)
    if not ident or not isinstance(raw, dict):
        return None
    isin, side, currency, _, _ = ident
    meta = raw.get('metadata') or {}
    model = raw.get('productModel') or {}
    if (raw.get('isin') != isin or raw.get('productVerified') is not True
            or meta.get('status') != 1 or meta.get('tradingHalted') is True
            or raw.get('sourceDisabled') or raw.get('sourceFailure')
            or (meta.get('currency') or raw.get('currency')) != currency
            or (meta.get('direction') or model.get('direction')) != side
            or (meta.get('direction') and model.get('direction') and meta['direction'] != model['direction'])):
        return None
    # Existing provider adapters validate backup venue/identity. This never fetches.
    candidates = []
    if (raw.get('found') is True and raw.get('marketOpen') is True
            and raw.get('priceKind') == 'issuer-bid-ask'):
        candidates.append(raw)
    if currency == 'EUR':
        for row in (raw.get('analysisQuote'), raw.get('secondaryQuote')):
            if isinstance(row, dict):
                from comdirect_quotes import matches_primary
                if matches_primary(raw, row):
                    candidates.append(row)
    elif currency == 'CHF':
        row = raw.get('thirdQuote')
        if isinstance(row, dict) and row.get('marketOpen') is True:
            from swissquote_quotes import matches_primary
            if matches_primary(raw, row):
                candidates.append(row)
    good = []
    for row in candidates:
        kind = row.get('priceKind')
        if (row.get('isin') != isin or row.get('currency') != currency
                or row.get('direction') not in (None, side)
                or kind not in ('issuer-bid-ask', 'market-observation')
                or row.get('delayed') is True or row.get('estimated') is True
                or not isinstance(row.get('source'), str) or not row['source']
                or not all(positive(row.get(k)) for k in ('bid', 'ask'))
                or row['ask'] < row['bid']):
            continue
        if kind == 'market-observation' and (row.get('isExecutableQuote') is not False or row.get('degiroExecutable') is not False):
            continue
        times = [clock(row.get(k)) for k in ('bidAt', 'askAt')]
        if any(at is None or not 0 <= now-at <= MAX_AGE_MS for at in times) or abs(times[0]-times[1]) > 30000:
            continue
        good.append(dict(identity=ident, bid=row['bid'], ask=row['ask'],
            source=row['source'], bidAt=times[0], askAt=times[1],
            dataAt=min(times), brokerVerified=False, executable=False))
    if not good:
        return None
    latest = max(p['dataAt'] for p in good)
    choices = [p for p in good if p['dataAt'] == latest]
    if len({(p['source'], p['bid'], p['ask']) for p in choices}) > 1:
        return None
    return choices[0]


def capture(trade_id, product, raw, now):
    """Reuse the response of the existing active-position issuer poll only."""
    if not isinstance(trade_id, str) or not trade_id:
        return
    try:
        pair = validated_pair(product, raw, now)
    except (ValueError, TypeError, AttributeError, ImportError):
        pair = None
    with _LOCK:
        if pair is None:
            _QUOTES.pop(trade_id, None)
            return
        old = _QUOTES.get(trade_id)
        if old and old['identity'] == pair['identity'] and old['source'] == pair['source']:
            if pair['dataAt'] < old['dataAt']:
                return
            if pair['dataAt'] == old['dataAt'] and (pair['bid'],pair['ask']) != (old['bid'],old['ask']):
                _QUOTES.pop(trade_id, None)
                return
        _QUOTES[trade_id] = pair
        while len(_QUOTES) > 8:
            _QUOTES.pop(next(iter(_QUOTES)))


def read(trade_id, product, now):
    with _LOCK:
        pair = _QUOTES.get(trade_id)
        if (not pair or pair['identity'] != identity(product)
                or not 0 <= now-pair['dataAt'] <= MAX_AGE_MS):
            return None
        return dict(pair, identity=list(pair['identity']))


def evidence(product, pair, previous, now):
    """Track a same-source observed gross peak, never label unknown costs net."""
    ident = identity(product)
    if ident is None:
        return None
    previous = previous if isinstance(previous, dict) and previous.get('identity') == ident else {}
    out = dict(identity=ident, status='awaiting-current-original-quote',
        source=previous.get('source'), dataAt=None, profitGross=None,
        lastObservedAt=previous.get('lastObservedAt'), lastBid=previous.get('lastBid'),
        peakGross=previous.get('peakGross'), peakAt=previous.get('peakAt'),
        givebackGross=None, netProfit=None, netPeak=None,
        netStatus='unknown-total-costs-and-execution', brokerVerified=False,
        modelStopChanged=False)
    if not isinstance(pair, dict) or pair.get('identity') != ident:
        return out
    at = pair.get('dataAt')
    if (not positive(at) or not 0 <= now-at <= MAX_AGE_MS
            or not all(positive(pair.get(k)) for k in ('bid','ask'))
            or pair['ask'] < pair['bid'] or not pair.get('source')
            or pair.get('brokerVerified') is not False or pair.get('executable') is not False):
        return out
    # Different venue/source or changed position meaning: start a new observed series.
    if previous.get('source') != pair['source']:
        out.update(peakGross=None, peakAt=None)
    elif positive(previous.get('lastObservedAt')):
        if at < previous['lastObservedAt'] or (at == previous['lastObservedAt'] and pair['bid'] != previous.get('lastBid')):
            return dict(out, status='conflicting-or-older-original-clock',
                lastObservedAt=previous['lastObservedAt'], lastBid=previous.get('lastBid'))
    gross = (pair['bid']-ident[3])*ident[4]
    if not math.isfinite(gross):
        return out
    peak = out['peakGross']
    if type(peak) not in (int,float) or not math.isfinite(peak) or gross > peak:
        out.update(peakGross=gross, peakAt=at)
    out.update(status='observed-gross-only', source=pair['source'], dataAt=at,
        lastObservedAt=at,lastBid=pair['bid'],bid=pair['bid'],ask=pair['ask'],
        profitGross=gross,givebackGross=max(0.,out['peakGross']-gross))
    return out
