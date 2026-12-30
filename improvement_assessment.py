"""Descriptive, versioned evidence review. Never grants a trading approval."""
import random
import math
from collections import defaultdict

VERSION='evidence-review-v1'
LABELS={'collecting':'Daten werden gesammelt','unclear':'Vorteil bisher unklar',
        'worse':'Variante schlechter in den untersuchten Fällen',
        'benefit':'Vorteil in den untersuchten Fällen'}


def regime(payload):
    context=(payload.get('evidence') or {}).get('context') or {}
    adx=context.get('adx');trend=context.get('trend')
    if type(adx) not in (int,float) or not math.isfinite(adx):return 'unknown'
    if adx<20:return 'sideways'
    return {'LONG':'rising','SHORT':'falling'}.get(trend,'unknown')


def _intervals(rows,scenarios):
    """Use the identical two-day block draw for both predeclared costs."""
    daily=defaultdict(list)
    for day,phase,p,o in rows:
        if o:
            daily[day].append(tuple(o['scenarios'][i]['candidate']-o['scenarios'][i]['baseline']
                                    for i in scenarios))
    days=sorted(daily)
    if len(days)<20:return [None]*len(scenarios)
    blocks=[]
    for i in range(0,len(days),2):
        values=[v for day in days[i:i+2] for v in daily[day]]
        blocks.append((len(values),*(sum(series) for series in zip(*values))))
    rng=random.Random(20261019)
    means=[[] for i in scenarios]
    for _ in range(1000):
        draw=rng.choices(blocks,k=len(blocks))
        counts,*sums=zip(*draw)
        n=sum(counts)
        for acc,series in zip(means,sums):
            acc.append(sum(series)/n)
    result=[]
    for series in means:
        series.sort()
        result.append(dict(low=series[24],high=series[974],days=len(days),blocks=len(blocks),
                method='Orientierender 95%-Bereich aus Zweitagesblöcken; keine allgemeine Gewinnzusage.'))
    return result


def interval(rows,scenario=0):
    return _intervals(rows,(scenario,))[0]


def assess(rows,comparison,real,progress,started,reliability):
    current=[r for r in rows if r[2].get('cohort')==comparison['cohort'] and r[1]=='validation']
    done=[r for r in current if r[3]];v=comparison['validation']
    enough=progress[2]==100
    bounds=_intervals(done,(0,1))
    differences=[s['difference'] for s in v['scenarios']]
    retained=v['retained']/v['count'] if v['count'] else 0
    code='collecting' if not done else 'unclear'
    if enough and all(b is not None for b in bounds):
        if all(d is not None and d<0 for d in differences) and all(b['high']<0 for b in bounds):code='worse'
        elif retained>=.4 and all(d is not None and d>0 for d in differences) and all(b['low']>0 for b in bounds):code='benefit'
    if not started:next_step='Start am 19. Oktober ab 08:00 Schweizer Zeit abwarten; Bob erfasst automatisch.'
    elif reliability['expected'] and (reliability['coveragePct'] or 0)<95:next_step='Bob sammelt weiter. Datenlücken müssen behoben werden, bevor das Qualitätsziel erreicht ist.'
    elif comparison['development']['count']<60 or comparison['development']['days']<10:next_step='Entwicklungsdaten vervollständigen; danach beginnt automatisch die getrennte Prüfung.'
    elif not enough:next_step='Spätere Prüffälle und vollständige Folgekurse sammeln; Regel unverändert lassen.'
    elif real['pairedCount']<20 or real['pairedDays']<10:next_step='Weitere zeitlich zugeordnete Abrechnungen vorhandener Trades auswerten; keine zusätzlichen Trades für die Statistik.'
    elif code=='benefit':next_step='Vorteil einschließlich Produktkosten und Marktphasen gesondert prüfen; noch keine automatische Übernahme.'
    elif code=='worse':next_step='Testvariante nicht übernehmen; Ursache prüfen und einen neuen Versuch getrennt planen.'
    else:next_step='Bisherige Regel beibehalten; für einen Vorteil fehlen eindeutige Nachweise.'
    regimes=[]
    for key,label in [('rising','Steigender Markt'),('falling','Fallender Markt'),('sideways','Seitwärtsmarkt'),('unknown','Marktphase nicht zugeordnet')]:
        selected=[r for r in done if regime(r[2])==key]
        diffs=[r[3]['scenarios'][0]['candidate']-r[3]['scenarios'][0]['baseline'] for r in selected]
        stress=[r[3]['scenarios'][1]['candidate']-r[3]['scenarios'][1]['baseline'] for r in selected]
        stress_mean=sum(stress)/len(stress) if stress else None
        days=len({r[0] for r in selected});mean=sum(diffs)/len(diffs) if diffs else None
        sufficient=len(selected)>=30 and days>=5 and key!='unknown'
        label_result='Noch zu wenige Fälle/Tage' if not sufficient else ('Beobachteter Vorteil' if mean>0 else 'Beobachteter Nachteil' if mean<0 else 'Kein Unterschied')
        regimes.append(dict(key=key,label=label,cases=len(selected),days=days,difference=mean,stressDifference=stress_mean,retained=sum(r[3]['keep'] for r in selected),avoidedLosses=sum(not r[3]['keep'] and r[3]['scenarios'][0]['baseline']<0 for r in selected),missedGains=sum(not r[3]['keep'] and r[3]['scenarios'][0]['baseline']>0 for r in selected),result=label_result))
    retained_false=sum(r[3]['keep'] and r[3]['directionalPct']<=0 for r in done)
    baseline_false=sum(r[3]['directionalPct']<=0 for r in done)
    net_delta=(real['pairedCandidateCHF']-real['pairedBaselineCHF'] if real['pairedCount'] and all(type(real.get(k)) in (int,float) for k in ('pairedCandidateCHF','pairedBaselineCHF')) else None)
    net_ready=real['pairedCount']>=20 and real['pairedDays']>=10 and net_delta is not None
    real_label='Nettovergleich noch unvollständig' if not net_ready else ('Rechnerischer Vorteil bei den erfassten Trades' if net_delta>0 else 'Testfilter hätte das erfasste Nettoergebnis verschlechtert' if net_delta<0 else 'Kein Netto-Unterschied bei den erfassten Trades')
    return dict(realLabel=real_label,version=VERSION,code=code,label=LABELS[code],nextStep=next_step,
        decision={'collecting':'weiter prüfen','unclear':'weiter prüfen','worse':'Testvariante verwerfen','benefit':'gesonderte Prüfung vorgeschlagen'}[code],
        independentCases=len(done),days=len({r[0] for r in done}),retainedPct=retained*100,
        independenceNote='Ein 60-Minuten-Fall je festem Zweistundenfenster. 30-Sekunden-Messungen sind keine zusätzlichen Testfälle. Fälle können weiterhin zusammenhängen; Unsicherheit wird nach Tagesblöcken betrachtet.',
        intervals=bounds,regimes=regimes,
        falseSignals=dict(baseline=baseline_false,candidate=retained_false,
            baselinePct=100*baseline_false/len(done) if done else None,
            candidatePct=100*retained_false/v['retained'] if v['retained'] else None),
        missedWinners=v['missedGains'],avoidedLosses=v['avoidedLosses'],
        netDifferenceCHF=(real['pairedCandidateCHF']-real['pairedBaselineCHF'] if real['pairedCount'] and all(type(real.get(k)) in (int,float) for k in ('pairedCandidateCHF','pairedBaselineCHF')) else None),
        priceAccuracy='Noch kein eigener Vorher-/Nachher-Nachweis in dieser Kampagne; keine Verbesserung behauptet.',
        automaticRuleChange=False,scope='Spot-Signaltest mit Kostenannahmen; reale Vergleichswerte betreffen nur tatsächlich gehandelte Fälle.')
