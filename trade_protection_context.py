"""Bounded advisory evidence, using only existing candles, quotes and receipts.
No additional provider reads, decisions, order changes or cost assumptions.
"""
import math
from trade_protection_observation import clock, identity, positive

SOURCES = {'biquote · XAU/USD Broker/MT5', 'XAUS · datierte XAU/USD-Historie'}
STEPS = {'1m': 60000, '5m': 300000, '15m': 900000, '30m': 1800000}


def frame(rows, step, now, count=3, max_age=None):
    # Existing bundles are chronologically ordered. Reject contradictory closes.
    if not isinstance(rows, list):
        return None
    if any(isinstance(b,dict) and b.get('isOpen') is False and positive(b.get('openTime')) and b['openTime']+step>now for b in rows[-16:]):
        return None
    selected = [b for b in rows[-16:] if isinstance(b, dict) and
                b.get('isOpen') is False and positive(b.get('openTime')) and
                b['openTime'] + step <= now][-count:]
    if len(selected) != count:
        return None
    source = selected[0].get('source')
    if not isinstance(source,str) or source not in SOURCES:
        return None
    if any(b.get('source') != source or b.get('instrument') != 'XAU/USD' or
           b.get('estimated') is True or b.get('providerIsOpen') is True or
           b['openTime'] % step or
           not all(positive(b.get(k)) for k in ('open','high','low','close')) or
           b['low'] > min(b['open'], b['close']) or
           b['high'] < max(b['open'], b['close']) or
           (i and b['openTime']-selected[i-1]['openTime'] != step)
           for i,b in enumerate(selected)):
        return None
    if not 0 <= now-selected[-1]['openTime']-step <= (step if max_age is None else max_age):
        return None
    return selected


def observation(rows, step, derived=False):
    if not rows:
        return {'available': False, 'direction': 'UNKNOWN'}
    closes = [b['close'] for b in rows]
    direction = ('LONG' if closes[0] < closes[1] < closes[2] else
                 'SHORT' if closes[0] > closes[1] > closes[2] else 'MIXED')
    return dict(available=True, direction=direction, source=rows[-1]['source'],
                closeAt=rows[-1]['openTime']+step, count=3,
                derivedFrom='15m' if derived else None)


def trend(bundle, side, now):
    """Compare three closed closes per frame; this is NOT a reversal prediction."""
    history=bundle.get('history') if isinstance(bundle,dict) else None
    rows=history.get('bars_by_tf') if isinstance(history,dict) else None
    rows=rows if isinstance(rows,dict) else {}
    frames = {}
    for tf,step in STEPS.items():
        native = frame(rows.get(tf), step, now)
        if tf == '30m' and not native and not rows.get(tf):
            # Derive only complete aligned pairs from exact consecutive 15m
            # originals. Never substitute a partial candle or missing interval.
            prior = frame(rows.get('15m'), STEPS['15m'], now, 6)
            if prior and prior[0]['openTime'] % step != 0:
                whole = frame(rows.get('15m'), STEPS['15m'], now, 7)
                prior = whole[:-1] if whole else None
            if prior and prior[0]['openTime'] % step == 0:
                native = [{**prior[i], 'close':prior[i+1]['close']} for i in (0,2,4)]
                frames[tf] = observation(native, step, True)
                continue
        frames[tf] = observation(native, step)
        if tf == '5m' and native:
            # Reuse the three already validated originals. This is the mean
            # of two true ranges, NOT a 14-period ATR or an added data read.
            spans=[max(b['high']-b['low'],abs(b['high']-a['close']),abs(b['low']-a['close']))
                   for a,b in zip(native,native[1:])]
            width=sum(spans)/2
            if positive(width):
                frames[tf].update(meanTrueRangeGold=width,trueRangeCount=2)
    phase = 'insufficient-evidence'
    if side in ('LONG','SHORT') and all(v['available'] for v in frames.values()):
        opposite = 'SHORT' if side == 'LONG' else 'LONG'
        short = [frames[k]['direction'] for k in ('1m','5m')]
        long = [frames[k]['direction'] for k in ('15m','30m')]
        if short == long == [side,side]:
            phase = 'aligned-closes'
        elif short == [opposite,opposite] and long == [side,side]:
            phase = 'possible-pullback'
        elif short == long == [opposite,opposite]:
            phase = 'broad-opposition-not-confirmed-reversal'
        else:
            phase = 'mixed-closes'
    return dict(phase=phase, frames=frames, comparisonOnly=True,
                affectsApproval=False, reversalConfirmed=False)


def finite_nonnegative(x):
    return type(x) in (int,float) and math.isfinite(x) and x >= 0


def acquisition_view(snapshot, evidence, market, previous, now):
    """Known acquisition cost + indicative bid/FX, before ANY future exit costs."""
    out = dict(status='missing-purchase-or-current-quote', beforeSaleCostsCHF=None,
               peakBeforeSaleCostsCHF=None, givebackBeforeSaleCostsCHF=None,
               breakEvenBeforeSaleCostsProduct=None, spreadCHF=None,
               netProfitCHF=None, brokerVerified=False, saleCostsKnown=False)
    product = snapshot.get('product') or {}
    purchase = snapshot.get('purchase') or {}
    ident = identity(product)
    if (not ident or snapshot.get('active') is not True or snapshot.get('purchaseIdentity') != ident or
        not isinstance(evidence,dict) or evidence.get('identity') != ident or
        evidence.get('status') != 'observed-gross-only' or
        not positive(evidence.get('bid')) or not positive(evidence.get('ask')) or
        evidence['ask'] < evidence['bid'] or not positive(evidence.get('dataAt')) or
        not 0 <= now-evidence['dataAt'] <= 90000):
        return out
    total,fee = purchase.get('totalCHF'),purchase.get('feesCHF')
    if (not positive(total) or not finite_nonnegative(fee) or fee >= total or
        purchase.get('source') not in (
            'Vom Nutzer bestätigte DEGIRO-Ausführung',
            'Weitergeleitete DEGIRO-Ausführungsbestätigung; keine unabhängige Brokerabfrage')):
        return out
    currency, entry, qty = ident[2:]
    if currency == 'CHF' and abs(total-(entry*qty+fee)) > .025:
        return dict(out,status='purchase-cost-conflict')
    def rate(code):
        item = (market.get('fxByCurrency') or {}).get(code) or {}
        fetched = clock(item.get('fetchedAt'))
        source_at = clock(item.get('sourceAt'))
        original = source_at is not None
        at = source_at if original else fetched
        if (fetched is None or at is None or not 0 <= now-fetched <= 90000
            or not 0 <= now-at <= 90000 or at>fetched or
            ('sourceAt' in item and item.get('sourceAt') is not None and not original) or
            abs(at-evidence['dataAt']) > 60000 or item.get('error') or
            not positive(item.get('rate'))):
            return None
        return item['rate'],at,original
    conversion = 1.
    fx_at = None
    fx_original = currency=='CHF'
    if currency == 'EUR':
        eur,chf = rate('EUR'),rate('CHF')
        if not eur or not chf or abs(eur[1]-chf[1])>60000:
            return dict(out,status='missing-co-timed-fx')
        conversion = chf[0]/eur[0]
        fx_at = min(eur[1],chf[1])
        fx_original = eur[2] and chf[2]
    if not positive(conversion) or not positive(qty*conversion):
        return dict(out,status='invalid-fx-conversion')
    money = evidence['bid']*qty*conversion-total
    spread = (evidence['ask']-evidence['bid'])*qty*conversion
    threshold = total/(qty*conversion)
    if not all(math.isfinite(x) for x in (money,spread,threshold)):
        return out
    key = [*ident,total,fee,evidence.get('source')]
    old = previous if isinstance(previous,dict) and previous.get('series') == key else {}
    peak = old.get('peakBeforeSaleCostsCHF')
    if type(peak) not in (int,float) or not math.isfinite(peak):
        peak = money
    peak = max(peak,money)
    return dict(out,status='estimated-before-sale-costs',series=key,
                quoteAt=evidence['dataAt'],fxAt=fx_at,fxOriginalClockVerified=fx_original,beforeSaleCostsCHF=money,
                peakBeforeSaleCostsCHF=peak,givebackBeforeSaleCostsCHF=max(0.,peak-money),
                spreadCHF=spread,breakEvenBeforeSaleCostsProduct=threshold,
                acquisitionTotalCHF=total,acquisitionFeesCHF=fee,
                indicativeBidProceedsCHF=evidence['bid']*qty*conversion,
                indicativeAskValueCHF=evidence['ask']*qty*conversion,
                bidAskSpreadProduct=evidence['ask']-evidence['bid'],
                spreadAlreadyInBid=True,acquisitionFeesAlreadyInTotal=True,
                exitFeeBudgetBeforeLossCHF=max(0.,money),exitFeesCHF=None,
                purchaseEvidence='reported-execution-receipt',netStatus='exit-costs-unknown')


def preserve_acquisition_peak(current, previous, snapshot):
    # A quote outage does not reset the historical peak. It also does not
    # pretend that the old calculation is current.
    if current.get('series') or not isinstance(previous,dict):
        return current
    series = previous.get('series')
    ident = identity(snapshot.get('product'))
    purchase = snapshot.get('purchase') or {}
    if (isinstance(series,list) and len(series)==8 and series[:5]==ident and snapshot.get('purchaseIdentity')==ident and
        series[5:7]==[purchase.get('totalCHF'),purchase.get('feesCHF')]):
        current.update(series=series,peakBeforeSaleCostsCHF=previous.get('peakBeforeSaleCostsCHF'))
    return current


def cached_stop_review(product, model_stop, accounts, now):
    """Compare only an unambiguous cached, full-quantity, native sell stop.
    The V1 order endpoint has no verified original status-as-of clock here.
    A retrieval or order placement time is NOT current live order status.
    """
    out = dict(status='no-exact-cached-stop', brokerVerified=False,
               activeStopVerified=False, modelStop=model_stop if positive(model_stop) else None,
               cachedStop=None, difference=None, originalStatusAt=None,
               coverageVerified=False, ordersPlaced=False)
    ident = identity(product)
    if not ident or not positive(model_stop) or not isinstance(accounts,list) or len(accounts)>3:
        return out
    if not accounts:
        return dict(out,status='provider-read-not-confirmed')
    candidates=[]
    matches=0
    for account in accounts:
        positions=account.get('positions') or []
        if len(positions)>1000:
            return dict(out,status='bounded-coverage-incomplete')
        for p in positions:
            if p.get('isin') != ident[0] or p.get('currency') != ident[2]:
                continue
            matches+=1
            try:
                units=float(p.get('units'))
            except (ValueError,TypeError):
                return dict(out,status='position-quantity-unverified')
            if units != ident[4] or p.get('csvLinkConflict'):
                return dict(out,status='position-quantity-unverified')
            orders=(account.get('journal') or {}).get('orders') or {}
            rows=orders.get('rows') or []
            retrieved=clock(orders.get('checkedAt'))
            if (orders.get('code')!='READ_OK' or orders.get('conflictingOrderIdentifiers') or
                retrieved is None or not 0<=now-retrieved<=21600000 or len(rows)>100):
                return dict(out,status='cached-orders-stale-or-incomplete')
            for row in rows:
                if (row.get('isin')!=ident[0] or row.get('securityCurrency')!=ident[2] or
                    row.get('currency')!=ident[2] or row.get('type')!='SELL' or
                    row.get('status')!='ACCEPTED' or row.get('orderType') not in ('STOP','STOP_LIMIT')):
                    continue
                try:
                    stop, total, filled, canceled = (float(row[k]) for k in ('stop','placedQuantity','quantity','canceledQuantity'))
                except (KeyError,ValueError,TypeError):
                    return dict(out,status='cached-stop-quantity-unverified')
                if (not positive(stop) or not positive(total) or
                    not finite_nonnegative(filled) or not finite_nonnegative(canceled) or
                    total-filled-canceled!=ident[4]):
                    return dict(out,status='cached-stop-quantity-unverified')
                candidates.append((stop,retrieved,row['orderType'],clock(account.get('positionsSourceAt'))))
    if matches!=1 or len(candidates)!=1:
        return dict(out,status='ambiguous-cached-stop' if matches>1 or len(candidates)>1 else out['status'])
    stop,retrieved,kind,positions_at=candidates[0]
    return dict(out,status='cached-unverified-stop-comparison',cachedStop=stop,
                orderType=kind,retrievedAt=retrieved,positionsSourceAt=positions_at,difference=stop-model_stop,
                currency=ident[2])
