"""Research-only KO stress and recorded quote replay.

Never contacts a broker. Source assertions require an independently verified
adapter; neither model returns nor quoted paper outcomes are real fills.
Conservative zero recovery on a barrier event is a stress assumption.
"""
import math

import gold_intraday_research as lab

VERSION = "gold-product-research-v1"
LEVERS = (5, 10, 15, 20, 30, 40, 50)
MAX_HOLD = 300


def number(x):
    return type(x) in (float,int) and math.isfinite(x)


def positive(x):
    return number(x) and x>0


def _check_inputs(side, capital, risk_fraction, fees):
    if (type(side) is not int or side not in (-1,1) or not positive(capital)
            or not positive(risk_fraction) or risk_fraction>1
            or not number(fees) or fees<0):
        raise ValueError("invalid research parameters")


def _path(raw):
    rows = lab.normalize(raw)
    if not 1 <= len(rows) <= MAX_HOLD:
        raise ValueError("invalid path length")
    if any(b["openTime"]-a["openTime"]!=lab.MINUTE for a,b in zip(rows,rows[1:])):
        return None
    return rows


def proxy_grid(raw, side, *, capital=1000., risk_fraction=.01,
               variable_cost=.006, fixed_fees=2.):
    """Compare equal maximum invested capital plus costs, not equal stop loss.

    Idealized linear, constant-financing turbo proxy. Barrier = entry +/- entry/L;
    not an issuer's actual terms. Entry at first open, exit at last close.
    No stop is assumed. Full loss on adverse barrier touch, including gaps
    inside a contiguous observed path; missing minutes produce unknown.
    """
    _check_inputs(side,capital,risk_fraction,fixed_fees)
    if not number(variable_cost) or not 0<=variable_cost<1:
        raise ValueError("invalid variable cost")
    rows = _path(raw)
    budget = capital*risk_fraction
    base = dict(version=VERSION,kind="theoretical_proxy",productNetValidated=False,
                automaticOrder=False,capital=capital,riskBudget=budget)
    if rows is None:
        return dict(base,status="unknown_gap",arms=[])
    stake = max(0.,(budget-fixed_fees)/(1+variable_cost))
    if stake<=0:
        return dict(base,status="insufficient_budget",arms=[])
    p = rows[0]["open"]
    arms = []
    for lev in LEVERS:
        barrier = p*(1-side/lev)
        knocked = any((b["low"]<=barrier if side==1 else b["high"]>=barrier)
                      for b in rows)
        gross = -stake if knocked else stake*lev*side*(rows[-1]["close"]/p-1)
        cost = stake*variable_cost+fixed_fees
        arms.append(dict(leverage=lev,assumedBarrier=barrier,
                         barrierDistancePct=100/lev,stake=stake,fees=cost,
                         knockedOut=knocked,net=gross-cost,
                         netAccountPct=100*(gross-cost)/capital,
                         fullLossBudget=budget))
    return dict(base,status="model_only",arms=arms)


def quote_replay(raw, quotes, *, side, isin, barrier, capital=1000.,
                 risk_fraction=.01, buy_fee=1., sell_fee=1.,
                 extra_cost=0., zero_recovery_cost=None):
    """Counterfactual paper replay using time-aligned recorded quotes.

    Each quote must refer to the same terms and instrument, with an observed
    source and conversion rate into account currency. Entry quote is at first
    bar OPEN; exit quote at last bar CLOSE. Quotes must be point observations,
    not end-of-minute quotes relabeled as opens. Require every boundary quote.
    The caller supplies externally verified constant KO terms for this window,
    fees/FX and a barrier-monitoring source. No executable-price claim.
    A touched barrier gets a separate conservative zero-recovery stress result.
    No inferred KO settlement. No order-book depth or fill assurance.
    """
    _check_inputs(side,capital,risk_fraction,buy_fee)
    if (not isinstance(isin,str) or len(isin)!=12 or not positive(barrier)
            or not number(sell_fee) or sell_fee<0 or not number(extra_cost)
            or extra_cost<0 or (zero_recovery_cost is not None and
            (not number(zero_recovery_cost) or zero_recovery_cost<0))):
        raise ValueError("invalid terms/costs")
    base = dict(version=VERSION,kind="recorded_quote_paper",
                isin=isin,productNetValidated=False,automaticOrder=False)
    rows = _path(raw)
    if rows is None:
        return dict(base,status="unknown_reference_gap")
    if not isinstance(quotes,list) or len(quotes)!=len(rows)+1:
        return dict(base,status="unknown_quote_coverage")
    expected = [b["openTime"] for b in rows]+[rows[-1]["openTime"]+lab.MINUTE]
    source = None
    currency = None
    for q,t in zip(quotes,expected):
        if (not isinstance(q,dict) or q.get("time")!=t or q.get("isin")!=isin
                or q.get("side")!=side or q.get("barrier")!=barrier
                or q.get("instrument")!="XAU/USD" or q.get("observed") is not True
                or q.get("estimated") is True or not q.get("source")
                or not q.get("fxSource") or q.get("fxTime")!=t
                or not all(positive(q.get(k)) for k in ("bid","ask","fxBuy","fxSell"))
                or q["ask"]<q["bid"] or q["fxBuy"]<q["fxSell"]
                or not isinstance(q.get("currency"),str) or not q["currency"]):
            return dict(base,status="unknown_quote_or_terms")
        if source is None:
            source,currency = (q["source"],q["fxSource"]),q["currency"]
        if source!=(q["source"],q["fxSource"]) or currency!=q["currency"]:
            return dict(base,status="unknown_source_change")
    p = rows[0]["open"]
    if side*(p-barrier)<=0:
        return dict(base,status="invalid_barrier_at_entry")
    first,last = quotes[0],quotes[-1]
    buy = first["ask"]*first["fxBuy"]
    fees = buy_fee+sell_fee+extra_cost
    # Budget against full capital loss, not an optimistic stop fill.
    maxfees = buy_fee+extra_cost+max(sell_fee,zero_recovery_cost or 0.)
    units = max(0, math.floor((capital*risk_fraction-maxfees)/buy))
    if units<1:
        return dict(base,status="insufficient_budget",units=0)
    stake = units*buy
    common = dict(base,units=units,stake=stake,riskBudget=capital*risk_fraction,
                  entryAsk=first["ask"],quoteCurrency=currency,quoteSource=source[0],
                  entryAt=expected[0],exitAt=expected[-1],
                  barrierDistancePct=100*side*(p-barrier)/p)
    knocked = any((b["low"]<=barrier if side==1 else b["high"]>=barrier)
                  for b in rows)
    if knocked:
        stress = -(stake+buy_fee+extra_cost+(zero_recovery_cost or 0.))
        return dict(common,status="barrier_touched_settlement_unknown",
                    net=None,zeroRecoveryStressNet=stress,
                    zeroRecoveryFeeAssumed=zero_recovery_cost is None)
    proceeds = units*last["bid"]*last["fxSell"]
    return dict(common,status="quote_based_paper_only",exitBid=last["bid"],
                proceeds=proceeds,fees=fees,net=proceeds-stake-fees,
                quoteFillVerified=False,barrierMonitoringComplete=False)


def compare_fixed_windows(raw, windows, *, capital=1000., risk_fraction=.01,
                          variable_cost=.006, fixed_fees=2.):
    """Compare every leverage on identical predeclared nonoverlapping windows.

    Windows: ordered dictionaries with inclusive start/end bar open timestamps
    and direction. Windows must be defined without observing their future
    outcomes. This helper cannot establish that provenance; the caller must.
    All returns are fixed-start-capital, additive stress-model outcomes, not
    account equity or a compound return. Missing windows remain unscored.
    """
    rows=lab.normalize(raw)
    if not isinstance(windows,list) or len(windows)>1000:
        raise ValueError("bounded windows required")
    ix={b["openTime"]:i for i,b in enumerate(rows)}
    totals={l:dict(leverage=l,trades=0,wins=0,losses=0,knockouts=0,net=0.,
                   worstNet=None) for l in LEVERS}
    unknown=0
    previous_end=-1
    for w in windows:
        if not isinstance(w,dict):
            raise ValueError("invalid window")
        start,end,side=w.get("start"),w.get("end"),w.get("side")
        if (type(start) is not int or type(end) is not int or start<=previous_end
                or start>end or (end-start)%lab.MINUTE or
                (end-start)//lab.MINUTE>=MAX_HOLD or type(side) is not int
                or side not in (-1,1)):
            raise ValueError("invalid or overlapping window")
        previous_end=end
        if start not in ix or end not in ix:
            unknown+=1
            continue
        result=proxy_grid(raw[ix[start]:ix[end]+1],side,capital=capital,
                          risk_fraction=risk_fraction,variable_cost=variable_cost,
                          fixed_fees=fixed_fees)
        if result["status"]!="model_only":
            unknown+=1
            continue
        for a in result["arms"]:
            t=totals[a["leverage"]]
            n=a["net"]
            t["trades"]+=1
            t["wins"]+=n>0
            t["losses"]+=n<0
            t["knockouts"]+=a["knockedOut"]
            t["net"]+=n
            t["worstNet"]=n if t["worstNet"] is None else min(t["worstNet"],n)
    for t in totals.values():
        t["meanNet"]=t["net"]/t["trades"] if t["trades"] else None
    return dict(version=VERSION,kind="fixed_budget_paired_proxy",windows=len(windows),
                unknownWindows=unknown,arms=list(totals.values()),
                status="descriptive_only" if len(windows)>unknown else "insufficient_evidence",
                productNetValidated=False,automaticOrder=False)
