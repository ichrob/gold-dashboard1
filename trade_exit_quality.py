"""Bounded model-exit evidence. No queries, new timers, trading or rule auto-tuning."""
import math
from trade_protection_observation import positive, identity

SOURCES={'biquote · XAU/USD Broker/MT5','XAUS · datierte XAU/USD-Historie'}
MAX_GAP=180000
VERSION='observed-exit-protection-v2'


def unavailable():
    return dict(version=VERSION,status='insufficient-current-evidence',
                earlyOpposition=False,modelStopChanged=False,brokerVerified=False,
                modelOnly=True,affectsApproval=False,reversalConfirmed=False)


def original_frame(value, step, now):
    if not isinstance(value,dict):
        return False
    at=value.get('closeAt')
    return (value.get('available') is True and value.get('count')==3
            and value.get('source') in SOURCES and value.get('derivedFrom') is None
            and positive(at) and at%step==0 and 0<=now-at<=step
            and value.get('direction') in ('LONG','SHORT','MIXED'))


def assess(t, market, previous, now):
    """Same current source clocks, same active identity, two closed 5m true ranges.

    The buffer is a fixed, unvalidated model hypothesis, not a broker stop,
    a net-profit guarantee, or an alternative entry permission.
    """
    out=unavailable()
    side=t.get('dir')
    entry,risk,p,at=(t.get('entry'),t.get('initialRisk'),market.get('price'),market.get('dataAt'))
    tid=t.get('tradeId')
    if (not isinstance(tid,str) or not tid or side not in ('LONG','SHORT')
        or market.get('ready') is not True or market.get('priceFresh') is not True
        or not all(positive(x) for x in (entry,risk,p,at)) or not 0<=now-at<=60000):
        return out
    frames=(market.get('tradeTrendEvidence') or {}).get('frames') or {}
    minute,five=frames.get('1m'),frames.get('5m')
    if not original_frame(minute,60000,now) or not original_frame(five,300000,now):
        return out
    if (minute['source']!=five['source'] or minute['closeAt']<five['closeAt']
        or at<max(minute['closeAt'],five['closeAt'])):
        return out
    width=five.get('meanTrueRangeGold')
    if not positive(width) or five.get('trueRangeCount')!=2:
        return out
    sign=1 if side=='LONG' else -1
    opposite='SHORT' if side=='LONG' else 'LONG'
    against=minute['direction']==five['direction']==opposite
    recovered=minute['direction']==five['direction']==side
    key=[tid,side,entry,risk,identity(t.get('product')),five['source']]
    prior=previous if isinstance(previous,dict) and previous.get('series')==key else {}
    old_at,old_price,peak=(prior.get('dataAt'),prior.get('price'),prior.get('favorableGold'))
    if positive(old_at) and (at<old_at or (at==old_at and old_price!=p)):
        return out
    if (not positive(old_at) or not positive(peak) or at-old_at>MAX_GAP
        or prior.get('status')!='observed-model-only'):
        peak=p
    else:
        peak=max(peak,p) if sign==1 else min(peak,p)
    current_r=sign*(p-entry)/risk
    peak_r=sign*(peak-entry)/risk
    # Wider trend context may strengthen an existing, conservative stop
    # hypothesis; it never loosens a ratcheted stop. Derived 30m is not
    # an independent native source, so only native co-sourced frames qualify.
    fifteen,thirty=frames.get('15m'),frames.get('30m')
    broad=(original_frame(fifteen,900000,now) and original_frame(thirty,1800000,now)
           and fifteen['source']==thirty['source']==five['source']
           and at>=max(fifteen['closeAt'],thirty['closeAt']))
    broad_against=broad and against and fifteen['direction']==thirty['direction']==opposite
    broad_aligned=broad and recovered and fifteen['direction']==thirty['direction']==side
    trend_mode=('broad-opposition' if broad_against else 'aligned-trend' if broad_aligned
                else 'short-opposition' if against else 'mixed-or-unverified')
    multiplier=.75 if broad_against else 1.0 if against else 1.5
    buffer=max(.25*risk,multiplier*width)
    clearance=max(.10*risk,.5*width)
    candidate=peak-sign*buffer
    candidate=min(candidate,p-clearance) if sign==1 else max(candidate,p+clearance)
    # Only favorable model stops, after sufficient observed excursion.
    # No candidate crosses the current source price; caller ratchets the stop.
    if (not all(math.isfinite(x) for x in (current_r,peak_r,buffer,clearance,candidate))
        or current_r<.25 or peak_r<(.5 if against else 1.)
        or not positive(candidate) or sign*(candidate-entry)<=0 or sign*(p-candidate)<=0):
        candidate=None
    return dict(out,status='observed-model-only',series=key,dataAt=at,price=p,
                favorableGold=peak,rangeSource=five['source'],rangeAt=five['closeAt'],
                minuteCloseAt=minute['closeAt'],meanTrueRangeGold=width,
                currentR=current_r,peakR=peak_r,bufferGold=buffer,
                earlyOpposition=against,shortFramesRecovered=recovered,
                trendPhase=(market.get('tradeTrendEvidence') or {}).get('phase'),
                trendProtection=trend_mode,
                candidateGoldStop=candidate,modelOnly=True)


def product_urgency(observed, previous, trend, now):
    """Original observed product bids, no stop/order or net execution claim.
    Reuse the existing quote series; one urgent escalation per positive peak.
    A new source, stale quote, repeated timestamp or long gap cannot escalate.
    Fixed thresholds are model hypotheses, not validated trading rules.
    """
    if not isinstance(observed,dict) or observed.get('status')!='observed-gross-only':
        return None
    old=previous if isinstance(previous,dict) else {}
    if old.get('identity')!=observed.get('identity') or old.get('source')!=observed.get('source'):
        return None
    at=observed.get('dataAt');before=old.get('lastObservedAt')
    peak=observed.get('peakGross');gross=observed.get('profitGross');giveback=observed.get('givebackGross')
    if (not all(positive(x) for x in (at,before,peak,giveback,observed.get('bid'),observed.get('ask')))
        or not 0<=now-at<=90000 or not 0<at-before<=MAX_GAP
        or type(gross) not in (int,float) or not math.isfinite(gross)):
        return None
    ident=observed.get('identity')
    if not isinstance(ident,list) or len(ident)!=5 or not positive(ident[4]):
        return None
    if old.get('urgentPeakAt')==observed.get('peakAt'):
        return None
    prev=old.get('lastObservedGross')
    if type(prev) not in (int,float) or not math.isfinite(prev) or gross>=prev:
        return None
    spread=(observed['ask']-observed['bid'])*ident[4]
    if spread<0 or not math.isfinite(spread):
        return None
    mode=trend.get('trendProtection') if isinstance(trend,dict) and trend.get('status')=='observed-model-only' else None
    # Crossing the observed gross purchase mark is independent of Gold.
    # For earlier escalation, require an actual distinct drop, materially
    # beyond quoted spread, accompanied by original short/broad opposition.
    crossed=prev>0 and gross<=0
    fraction=.30 if mode=='broad-opposition' else .50
    adverse=mode in ('broad-opposition','short-opposition')
    material=adverse and giveback>=max(peak*fraction,2*spread) and prev-gross>=max(peak*.10,spread)
    if not (crossed or material):
        return None
    return 'gross-purchase-mark-crossed' if crossed else 'material-observed-giveback'


def urgent_stop(t, market, review, old, desired, notified, now):
    """A bounded bypass of regular cooldown only for material new evidence.
    Existing minimum change, direction guards, and urgent exit/KO rules stay.
    """
    if (review.get('status')!='observed-model-only' or review.get('trendProtection')!='broad-opposition'
        or not positive(review.get('minuteCloseAt')) or old.get('urgentStopBarAt')==review['minuteCloseAt']
        or not all(positive(x) for x in (desired,notified,t.get('initialRisk'),t.get('entry')))
        or now-old.get('urgentStopAt',-60000)<60000):
        return False
    sign=1 if t.get('dir')=='LONG' else -1
    return (sign*(desired-notified)>=.5*t['initialRisk'] and sign*(desired-t['entry'])>0)
