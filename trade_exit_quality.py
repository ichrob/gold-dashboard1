"""Bounded model-exit evidence. No queries, new timers, trading or rule auto-tuning."""
import math
from trade_protection_observation import positive, identity

SOURCES={'biquote · XAU/USD Broker/MT5','XAUS · datierte XAU/USD-Historie'}
MAX_GAP=180000
VERSION='observed-exit-protection-v1'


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
    multiplier=1.0 if against else 1.5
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
                candidateGoldStop=candidate,modelOnly=True)
