"""Conservative, bounded holiday/restart and observation-only review helpers.

No API calls, no account writes, no broker order actions, no assumed fills.
"""
import copy
import hashlib
import json
import math
from trade_protection_observation import clock, identity, positive

MAX_POSITIONS=1000
MAX_REPLAY=20000
MAX_ACCEPTED=8
TTL_MS=180000


def existing_holding_pair(product, snapshot, now):
    """Consume a pre-existing holder observation for an exact journal position.

    A chart, estimated price, stale holding or ambiguous account cannot replace
    the dedicated monitor. Only original native issuer bid/ask is admissible.
    """
    ident=identity(product)
    if not ident or not isinstance(snapshot,dict) or snapshot.get('completeConnections') is not True:
        return None
    accounts=snapshot.get('accounts')
    if not isinstance(accounts,list) or len(accounts)>3:
        return None
    found=[]
    for account in accounts:
        positions=account.get('positions') or []
        if len(positions)>MAX_POSITIONS:
            return None
        for row in positions:
            if row.get('isin')!=ident[0] or row.get('currency')!=ident[2]:
                continue
            found.append((account,row))
    if len(found)!=1:
        return None
    account,p=found[0]
    at=clock(account.get('positionsSourceAt'))
    try:
        units=float(p.get('units'))
    except (ValueError,TypeError):
        return None
    if (units!=ident[4] or p.get('csvLinkConflict') or
        account.get('freshnessMode')!='realtime' or at is None or not 0<=now-at<=690000):
        return None
    q=p.get('issuerObservation') or {}
    if (q.get('isin')!=ident[0] or q.get('currency')!=ident[2] or
        q.get('identityVerified') is not True or q.get('ended') is not False or
        q.get('kind')!='issuer-bid-ask' or q.get('source')!='BNP Paribas · Depotbeobachtung' or
        q.get('sourceFailure') or q.get('estimated') is True or q.get('delayed') is True):
        return None
    try:
        bid,ask=(float(q[k]) for k in ('bid','ask'))
    except (KeyError,ValueError,TypeError):
        return None
    bid_at,ask_at=clock(q.get('bidAt')),clock(q.get('askAt'))
    if (not positive(bid) or not positive(ask) or ask<bid or
        bid_at is None or ask_at is None or not 0<=now-bid_at<=90000 or
        not 0<=now-ask_at<=90000 or abs(bid_at-ask_at)>30000):
        return None
    return dict(identity=ident,bid=bid,ask=ask,source=q['source'],
                bidAt=bid_at,askAt=ask_at,dataAt=min(bid_at,ask_at),
                brokerVerified=False,executable=False,holdingObservation=True)


def pause_state(state, previous, requested, now):
    """Keep the exact prior plan and historical checkpoints during a pause.

    Never relabel an old product price, stop comparison or trend as current.
    """
    old=(previous or {}).get('trade') or {}
    if not requested or not isinstance(requested.get('tradeId'),str) or old.get('tradeId')!=requested.get('tradeId') or old.get('dir')!=requested.get('dir'):
        return state
    state['trade']=copy.deepcopy(old)
    state['tradePause']={'status':'market-pause','checkedAt':now,'currentQuoteVerified':False}
    prior=(previous or {}).get('productProfitEvidence') or {}
    if identity(old.get('product')) is not None and prior.get('tradeId')==old.get('tradeId') and prior.get('identity')==identity(old.get('product')):
        retained={k:copy.deepcopy(prior.get(k)) for k in ('tradeId','identity','source','lastObservedAt',
            'lastBid','peakGross','peakAt','lastObservedGross','warnedPeakAt')}
        retained.update(status='market-pause-historical-only',dataAt=None,profitGross=None,
            givebackGross=None,givebackAlert=False,declines=0,netProfit=None,netPeak=None,
            netStatus='unknown-total-costs-and-execution',brokerVerified=False,modelStopChanged=False)
        state['productProfitEvidence']=retained
    state['tradeTrendEvidence']={'phase':'insufficient-evidence','comparisonOnly':True,'affectsApproval':False}
    state.pop('cachedStopReview',None)
    state.pop('stopCostGap',None)
    state.pop('acquisitionEvidence',None)
    state.pop('continuedCalculation',None)
    state.pop('exitProtectionEvidence',None)
    if (previous or {}).get('journalConnected')==requested.get('tradeId')+':v2':
        state['journalConnected']=previous['journalConnected']
    return state


def group_key(message, group=None):
    """Exact semantic notification fingerprint; never persist body or endpoint."""
    data=message.get('data') or {}
    v={k:data.get(k) for k in ('kind','eventKind','events','tradeId','direction','dataAt','signalBarAt','productQuoteAt','test','riskOnly')}
    if group is not None:
        # New original source clocks are new evidence, even with equal words.
        clocks=[]
        for event in group:
            d=event.get('data') or {}
            fields={k:d.get(k) for k in ('eventKind','tradeId','dataAt','signalBarAt','productQuoteAt')}
            if not any(positive(fields.get(k)) for k in ('dataAt','signalBarAt','productQuoteAt')):
                return None
            clocks.append(fields)
        v['eventClocks']=clocks
    v.update(title=message.get('title'),body=message.get('body'),tag=message.get('tag'))
    return hashlib.sha256(json.dumps(v,sort_keys=True,ensure_ascii=False,separators=(',',':')).encode()).hexdigest()


def accepted_groups(previous, now):
    result={}
    old=(previous or {}).get('partialPushAccepted') or {}
    if not isinstance(old,dict):
        return result
    for key,until in list(old.items())[-MAX_ACCEPTED:]:
        if (isinstance(key,str) and len(key)==64 and all(c in '0123456789abcdef' for c in key)
            and type(until) is int and now < until <= now+TTL_MS):
            result[key]=until
    return result


def remember_accepted(groups,key,now,expires):
    if type(expires) not in (int,float) or not math.isfinite(expires):
        expires=now+TTL_MS
    until=int(min(expires,now+TTL_MS))
    if key is not None and until>now:
        groups[key]=until
    while len(groups)>MAX_ACCEPTED:
        groups.pop(next(iter(groups)))


def stop_cost_gap(acquisition, model_stop, quote, now, model_point=None):
    """Compare a model stop to known acquisition costs, not a new order."""
    out=dict(status='insufficient-evidence',modelStop=model_stop if positive(model_stop) else None,
             observedBid=None,breakEvenBeforeSaleCostsProduct=None,belowAcquisitionCost=None,
             modelStopChanged=False,brokerVerified=False,saleCostsKnown=False)
    if (not isinstance(acquisition,dict) or acquisition.get('status')!='estimated-before-sale-costs' or
        not isinstance(quote,dict) or quote.get('status')!='observed-gross-only' or
        not positive(quote.get('dataAt')) or not 0<=now-quote['dataAt']<=90000 or
        quote['dataAt']!=acquisition.get('quoteAt') or not positive(model_stop) or
        not positive(quote.get('bid')) or not positive(acquisition.get('breakEvenBeforeSaleCostsProduct'))):
        return out
    ident=quote.get('identity')
    if not isinstance(ident,list) or len(ident)!=5 or not isinstance(model_point,dict) or model_point.get('currency')!=ident[2]:
        return out
    model_at=clock(model_point.get('spotAt'))
    if model_at is None or not 0<=now-model_at<=60000 or abs(model_at-quote['dataAt'])>60000:
        return out
    threshold=acquisition['breakEvenBeforeSaleCostsProduct']
    bid=quote['bid']
    if model_stop>=bid:
        return dict(out,status='model-stop-not-below-observed-bid',observedBid=bid)
    return dict(out,status='read-only-acquisition-comparison',observedBid=bid,
                breakEvenBeforeSaleCostsProduct=threshold,belowAcquisitionCost=model_stop<threshold,
                distanceToAcquisitionCost=threshold-model_stop)


def replay(rows, snapshot, bounds=None):
    """Offline comparison of distinct original quoted observations.

    Compare observed mark-to-market (no fill) and first observed giveback after
    a positive peak. Never extrapolate missing quotes or claim strategy P&L.
    This uses the existing stored observation query; no new DB/market fetch.
    """
    out=dict(status='insufficient-original-observations',paperOnly=True,
             executionVerified=False,ruleChanged=False,observations=0,
             observedPeakCHF=None,finalObservedCHF=None,givebackObservedCHF=None,
             firstGivebackAt=None,firstGivebackBeforeSaleCostsCHF=None,
             exitCostScenarioCHF=None,scenarioMarkCHF=None,truncated=False,
             rowsConsidered=len(rows),excludedRows=0,duplicateRows=0,completeTimelineVerified=False,
             strategyComparisons=[],winnerConfirmed=False,observedRanking=[],
             rankingStatus='insufficient-original-observations',recommendationTiming=None)
    ident=identity(snapshot.get('product'))
    if not ident or snapshot.get('purchaseIdentity')!=ident:
        return out
    if len(rows)>=MAX_REPLAY:
        return dict(out,status='bounded-history-incomplete',truncated=True)
    seen={}
    quote_pairs={}
    conflicting=0
    advisory=None
    fx_original=True
    excluded=0
    duplicates=0
    purchase=snapshot.get('purchase') or {}
    for recorded,p in rows:
        q=p.get('productProfitEvidence') or {}
        a=p.get('acquisitionEvidence') or {}
        at=q.get('dataAt')
        value=a.get('beforeSaleCostsCHF')
        series=a.get('series')
        if (q.get('identity')!=ident or q.get('status')!='observed-gross-only' or
            not positive(at) or a.get('quoteAt')!=at or a.get('status')!='estimated-before-sale-costs' or
            not isinstance(series,list) or len(series)!=8 or series[:5]!=ident or
            series[5:7]!=[purchase.get('totalCHF'),purchase.get('feesCHF')] or series[7]!=q.get('source') or
            not isinstance(q.get('source'),str) or not q['source'] or q.get('brokerVerified') is not False or
            type(value) not in (int,float) or not math.isfinite(value)):
            excluded+=1
            continue
        try:
            recorded_ms=recorded.timestamp()*1000 if recorded.tzinfo is not None else None
            if recorded_ms is None or not 0<=recorded_ms-at<=90000:
                excluded+=1
                continue
            if bounds and not bounds[0].timestamp()*1000<=at<=bounds[1].timestamp()*1000:
                excluded+=1
                continue
        except (AttributeError,ValueError,TypeError,OverflowError):
            excluded+=1
            continue
        # Same original quote may be recorded repeatedly; don't choose a
        # favorable FX observation retrospectively. Use the first recorded one.
        key=(q.get('source'),at)
        if key in seen:
            duplicates+=1
            if quote_pairs[key]!=(q.get('bid'),q.get('ask')):
                conflicting+=1
        else:
            quote_pairs[key]=(q.get('bid'),q.get('ask'))
        if key not in seen and ident[2]=='EUR' and a.get('fxOriginalClockVerified') is not True:
            fx_original=False
        seen.setdefault(key,value)
        # Only the actual recorded advisory belonging to this exact trade.
        # The quote is a contemporaneous reference mark, not a sale price.
        events=p.get('recommendations')
        if isinstance(events,list) and isinstance(snapshot.get('tradeId'),str):
            for event in events[:32]:
                d=event.get('data') if isinstance(event,dict) else None
                if not isinstance(d,dict):continue
                generated=d.get('generatedAt')
                if (d.get('tradeId')!=snapshot['tradeId'] or d.get('kind')!='trade'
                    or d.get('test') is True or d.get('eventKind') not in EXIT_ADVISORIES
                    or not positive(generated) or not at<=generated<=recorded_ms
                    or generated-at>90000 or recorded_ms-generated>90000
                    or (bounds and not bounds[0].timestamp()*1000<=generated<=bounds[1].timestamp()*1000)):
                    continue
                if advisory is None or generated<advisory['generatedAt']:
                    advisory=dict(generatedAt=generated,quoteAt=at,eventKind=d['eventKind'],source=q['source'])
    out.update(excludedRows=excluded,duplicateRows=duplicates,conflictingOriginalClocks=conflicting)
    if conflicting:
        return dict(out,status='conflicting-original-quotes',rankingStatus='conflicting-original-quotes')
    if len(seen)<3 or len({k[0] for k in seen})!=1:
        return out
    points=sorted([(at,value) for (_,at),value in seen.items()])
    if any(b[0]-a[0]>180000 for a,b in zip(points,points[1:])):
        return dict(out,status='original-observation-gap',observations=len(points))
    peak=points[0][1]; first=None
    for at,value in points[1:]:
        if first is None and peak>0 and value<peak:
            first=(at,value)
        peak=max(peak,value)
    final=points[-1][1]
    out.update(status='partial-observed-mark-comparison-only' if excluded else 'observed-mark-comparison-only',observations=len(points),observedPeakCHF=peak,
               finalObservedCHF=final,givebackObservedCHF=max(0,peak-final))
    if first:
        out.update(firstGivebackAt=first[0],firstGivebackBeforeSaleCostsCHF=first[1])
    out['strategyComparisons']=compare_observed_strategies(points)
    out['strategyComparisonScope']='same observed marks; no hypothetical fills or confirmed strategy profitability'
    if not excluded and fx_original:
        out['observedRanking']=rank_observed(out['strategyComparisons'])
        out['rankingStatus']='bounded-observed-marks-only'
    else:
        out['rankingStatus']='excluded-observations-no-ranking' if excluded else 'original-fx-clock-not-verified'
    if advisory and advisory['source']==next(iter(seen))[0]:
        out['recommendationTiming']=review_advisory(points,advisory)
        if out['recommendationTiming'] and (excluded or not fx_original):
            out['recommendationTiming']['status']='partial-observed-advisory-timing-only'
    # A documented historical sale fee can support a retrospective scenario,
    # never a beforehand-known fee or an executed hypothetical sale.
    settlement=snapshot.get('settlement') or {}
    fee=settlement.get('saleFeesCHF')
    if (snapshot.get('active') is False and type(fee) in (int,float) and math.isfinite(fee) and fee>=0
        and settlement.get('source') in ('DEGIRO-Bestätigungen, vom Nutzer zur Dokumentation freigegeben',
                    'Zwei abgeglichene Original-Mailbelege, keine direkte DEGIRO-API')):
        out.update(exitCostScenarioCHF=fee,scenarioMarkCHF=final-fee,
                   scenarioKind='retrospective-known-sale-fee-only')
        for row in out['strategyComparisons']:
            row['retrospectiveSaleFeeScenarioCHF']=row['comparisonMarkBeforeSaleCostsCHF']-fee
    return out


def compare_observed_strategies(points):
    """Fixed paper comparison: evaluate thresholds only on observed marks.

    No extrapolation, interpolation, fill price, recommendation or tuning.
    Every mark is before unknown sale costs; no claim of avoiding a loss.
    """
    rules=(('hold-to-last-observation',None),
           ('positive-peak-break-even',1.0),
           ('giveback-50pct-of-observed-positive-peak',0.5),
           ('giveback-25pct-of-observed-positive-peak',0.25))
    results=[]
    for name,fraction in rules:
        peak=points[0][1]; trigger=None
        for at,value in points[1:]:
            peak=max(peak,value)
            if fraction is not None and peak>0 and value<peak and value<=peak*(1-fraction):
                trigger=(at,value,peak)
                break
        final_at,final=points[-1]
        results.append(dict(rule=name,status='observed-threshold-crossing' if trigger else 'no-observed-crossing',
            triggerAt=trigger[0] if trigger else None,
            triggerMarkBeforeSaleCostsCHF=trigger[1] if trigger else None,
            observedPeakBeforeTriggerCHF=trigger[2] if trigger else peak,
            lastObservedAt=final_at,lastObservedBeforeSaleCostsCHF=final,
            comparisonAt=trigger[0] if trigger else final_at,
            comparisonMarkBeforeSaleCostsCHF=trigger[1] if trigger else final,
            comparisonBasis='first-observed-crossing' if trigger else 'last-observation-no-exit',
            hypotheticalFill=None,netProfitCHF=None,executionVerified=False))
    return results


EXIT_ADVISORIES={'profit-weak','reversal','product-giveback','stop-hit','risk-exit','personal-risk','ko-hit'}


def rank_observed(rows):
    # Equal marks share a rank. A no-crossing rule uses the final observation,
    # labelled as such; never treat it as an execution.
    ordered=sorted(rows,key=lambda row:(-round(row['comparisonMarkBeforeSaleCostsCHF'],2),row['rule']))
    result=[]
    rank=None
    previous=None
    for i,row in enumerate(ordered,1):
        mark=row['comparisonMarkBeforeSaleCostsCHF']
        cents=round(mark,2)
        if cents!=previous:rank=i
        result.append(dict(rule=row['rule'],rank=rank,markBeforeSaleCostsCHF=mark,
            at=row['comparisonAt'],basis=row['comparisonBasis'],executionVerified=False))
        previous=cents
    return result


def review_advisory(points, advisory):
    # Use the first observed mark for that original quote clock, not a
    # favorable duplicate FX re-mark or a fabricated execution.
    at=advisory['quoteAt']; generated=advisory['generatedAt']
    mark=next((value for stamp,value in points if stamp==at),None)
    if mark is None:return None
    before=[value for stamp,value in points if stamp<=at]
    after=[value for stamp,value in points if stamp>generated]
    prior=max(before)
    return dict(status='observed-advisory-timing-only',eventKind=advisory['eventKind'],
        generatedAt=generated,quoteAt=at,referenceMarkBeforeSaleCostsCHF=mark,
        earlierObservedPeakCHF=prior,priorGivebackCHF=max(0.,prior-mark),
        laterObservations=len(after),laterBestObservedCHF=max(after) if after else None,
        laterWorstObservedCHF=min(after) if after else None,
        possibleEarlierExitCostCHF=max(0.,max(after)-mark) if after else None,
        possibleFurtherLossCHF=max(0.,mark-min(after)) if after else None,
        finalObservedCHF=after[-1] if after else None,
        executionVerified=False,tooEarlyConfirmed=False,tooLateConfirmed=False)

