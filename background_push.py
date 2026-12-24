"""Durable per-device push transitions. No broker/order actions."""
import copy
import json
import math
import re
import signal
import subprocess
import evaluator_runtime
import ko_protection
import trade_protection_observation
import trade_protection_context
import trade_holiday_review
import trade_exit_quality
import time
from pathlib import Path


from datetime import datetime, time as clock_time, timedelta
from zoneinfo import ZoneInfo


def gold_weekend_close(now_ms):
    """Friday 23:00 until Monday 00:00, in Zurich local time. Holidays are separate."""
    zurich = ZoneInfo('Europe/Zurich')
    current = datetime.fromtimestamp(now_ms / 1000, zurich)
    weekday = current.weekday()
    if weekday == 4 and current.hour >= 23:
        days_since_friday = 0
    elif weekday == 5:
        days_since_friday = 1
    elif weekday == 6:
        days_since_friday = 2
    else:
        return None
    friday = current.date() - timedelta(days=days_since_friday)
    return int(datetime.combine(friday, clock_time(23), tzinfo=zurich).timestamp() * 1000)


def gold_weekend_seconds_remaining(now_ms=None):
    """Seconds until Monday 00:00 Europe/Zurich, including DST transitions."""
    now_ms = int(time.time() * 1000) if now_ms is None else now_ms
    close_ms = gold_weekend_close(now_ms)
    if close_ms is None:
        return 0
    zurich = ZoneInfo('Europe/Zurich')
    friday = datetime.fromtimestamp(close_ms / 1000, zurich).date()
    monday = datetime.combine(friday + timedelta(days=3), clock_time(0), tzinfo=zurich)
    return max(0, (monday.timestamp() * 1000 - now_ms) / 1000)


def degiro_session(now_ms=None):
    """User-confirmed routine 08:00–22:00 Zurich, with 07:30 warm-up.

    This is a user trading workflow window, not an exchange-hours guarantee.
    Never use it to claim the underlying gold market is closed.
    """
    now_ms = int(time.time() * 1000) if now_ms is None else now_ms
    local = datetime.fromtimestamp(now_ms / 1000, ZoneInfo('Europe/Zurich'))
    if gold_weekend_close(now_ms) is not None:
        return 'weekend'
    minute = local.hour * 60 + local.minute
    if 450 <= minute < 480 and local.weekday() < 5:
        return 'preparation'
    if 480 <= minute < 1320 and local.weekday() < 5:
        return 'trading'
    return 'night'


def trade_monitor_open(now_ms=None):
    """Zurich monitoring window, including confirmed product-market closures."""
    from closed_market_policy import closed_seconds
    now_ms = int(time.time() * 1000) if now_ms is None else now_ms
    if degiro_session(now_ms) != 'trading':
        return False
    day = datetime.fromtimestamp(now_ms / 1000, ZoneInfo('Europe/Zurich')).date()
    # Bob's product holiday policy: fixed year-end dates and Easter closures.
    if (day.month, day.day) in {(1, 1), (5, 1), (12, 24), (12, 25), (12, 26), (12, 31)}:
        return False
    if day.month in (3, 4):
        # Gregorian Easter (Oudin algorithm), evaluated only in March and April.
        year = day.year
        century = year // 100
        golden = year % 19
        epact = (century - century // 4 - (8 * century + 13) // 25 + 19 * golden + 15) % 30
        offset = epact - (epact // 28) * (1 - (epact // 28) * (29 // (epact + 1)) * ((21 - golden) // 11))
        weekday = (year + year // 4 + offset + 2 - century + century // 4) % 7
        easter_sunday = day.replace(month=3, day=28) + timedelta(days=offset - weekday)
        if (day - easter_sunday).days in (-2, 1):
            return False
    return not closed_seconds('products', now_ms)


def degiro_entry_allowed(now_ms=None):
    return degiro_session(now_ms) == 'trading'


def degiro_seconds_to_transition(now_ms=None):
    """Bound polling sleeps so the 07:30/08:00/22:00 phase is not missed."""
    now_ms = int(time.time() * 1000) if now_ms is None else now_ms
    local = datetime.fromtimestamp(now_ms / 1000, ZoneInfo('Europe/Zurich'))
    boundaries = []
    for offset in range(5):
        day = local.date() + timedelta(days=offset)
        if day.weekday() >= 5:
            continue
        for h, m in ((7, 30), (8, 0), (22, 0), (23, 0)):
            boundary = datetime.combine(day, clock_time(h, m), tzinfo=local.tzinfo)
            delta = boundary.timestamp() - now_ms / 1000
            if delta > 0:
                boundaries.append(delta)
    weekend_left = gold_weekend_seconds_remaining(now_ms)
    if weekend_left:
        boundaries.append(weekend_left)
    return min(boundaries) if boundaries else 300


def degiro_poll_seconds(now_ms=None, active_trade=False):
    phase = degiro_session(now_ms)
    if phase == 'weekend':
        return gold_weekend_seconds_remaining(now_ms)
    if phase in ('trading', 'preparation'):
        return 30
    return min(300, degiro_seconds_to_transition(now_ms))



def night_history_retry(poll_seconds, *, session, active_trade, needs_recheck, retry_used):
    """One bounded additional check after stale technical data in night mode.

    Keep live-trade/regular session cadence and all source clocks unchanged.
    The next cycle returns to the regular night cadence, even if still stale.
    """
    if (session == 'night' and not active_trade and needs_recheck
            and not retry_used and poll_seconds > 60):
        return 60, True
    return poll_seconds, False


def study_source_edge_delay(poll_seconds, elapsed_seconds, wall_seconds, *,
                            session, active_trade=False):
    """Bound the next scanner study fetch to the next observed 30s source edge.

    The ordinary scanner poll may land just BEFORE the provider advances from
    :00/:30, postponing a complete study bundle for almost another 30 seconds.
    In the paper-study trading window, use the sooner of the original deadline
    and the next :05/:35 UTC boundary. This is only a scheduling hint: do not
    alter provider timestamps, source admission, snapshots, or risk checks.
    Live-trade monitoring, errors, night/weekend schedules retain their old
    cadence. Never exceed the original poll interval or create a tight loop.
    """
    try:
        elapsed = float(elapsed_seconds)
        interval = float(poll_seconds)
        normal = max(1.0, interval - elapsed)
        if (session != 'trading' or active_trade or interval != 30.0
                or not all(math.isfinite(v) for v in (elapsed, interval, wall_seconds))):
            return normal
        # Original XAU spot updates observed on :00/:30; five seconds allow
        # the existing provider cache and bounded bundle build to settle.
        phase = (float(wall_seconds) - 5.0) % 30.0
        next_edge = 30.0 - phase if phase else 30.0
        return min(normal, max(1.0, next_edge))
    except (TypeError, ValueError, OverflowError):
        # Preserve the ordinary retry interval for malformed clocks.
        return max(1.0, float(poll_seconds) - float(elapsed_seconds))



def weekend_quote_at_close(now_ms, data_at):
    """Only a near-close quote can justify a normal weekend pause, never old failures."""
    close_at = gold_weekend_close(now_ms)
    return (close_at is not None and positive(data_at) and
            close_at - 20 * 60000 <= data_at <= close_at + 5 * 60000 and
            data_at <= now_ms)


def daily_gold_rollover_pause(now_ms, analysis_bar_at, data_at):
    """Narrow XAU/USD candle pause, not a generic overnight data outage.

    Spot/MT5 gold commonly pauses at 17:00–18:00 America/New_York.
    Require both a genuine recent pre-close analysis candle and a *fresh*
    independent spot observation. Neither clock is rewritten. This must
    not replace an analysis-error alarm or the active-trade risk monitor.
    """
    eastern = ZoneInfo('America/New_York')
    local = datetime.fromtimestamp(now_ms / 1000, eastern)
    if local.weekday() > 3 or local.hour != 17:
        return False
    close_at = int(datetime.combine(local.date(), clock_time(17), tzinfo=eastern).timestamp() * 1000)
    return (positive(analysis_bar_at) and
            close_at - 20 * 60000 <= analysis_bar_at <= close_at and
            positive(data_at) and close_at - 60000 <= data_at <= now_ms and
            0 <= now_ms - data_at <= 90000)


def daily_gold_reopening_wait(now_ms, market, previous):
    """Only the first not-yet-due 15m close after a corroborated rollover.

    This is a notification classification, never a fresh technical analysis.
    Require the same original pre-close BiQuote candle, healthy pre-pause
    evidence, fresh independent spot, and strictly 15m freshness warnings.
    A missing source clock, new outage, other timeframe or open trade must
    stay on the ordinary alert path.
    """
    eastern = ZoneInfo('America/New_York')
    local = datetime.fromtimestamp(now_ms / 1000, eastern)
    if local.weekday() > 3 or local.hour != 18 or local.minute >= 15:
        return False
    if previous.get('dataStatus') not in ('rollover', 'reopening') or previous.get('rolloverPrecloseHealthy') is not True:
        return False
    if previous.get('announcedHealthy') is not True:
        return False
    preclose = int(datetime.combine(local.date(), clock_time(17), tzinfo=eastern).timestamp() * 1000) - 900000
    snapshot = market.get('analysisSnapshot') or {}
    prior = (previous.get('lastAnalysis') or {}).get('analysisSnapshot') or {}
    if not isinstance(snapshot, dict) or not isinstance(prior, dict):
        return False
    if not (snapshot.get('timeframe') == prior.get('timeframe') == '15m'
            and snapshot.get('inputSource') == prior.get('inputSource') == 'biquote · XAU/USD Broker/MT5'
            and snapshot.get('lastInputOpenTime') == prior.get('lastInputOpenTime') == market.get('analysisBarAt') == preclose):
        return False
    if (market.get('session') or {}).get('entryAllowed') is not False:
        return False
    if market.get('priceFresh') is not True or market.get('analysisError') is True or market.get('ready') is True:
        return False
    stamp = market.get('dataAt')
    if not positive(stamp) or not 0 <= now_ms-stamp <= 90000:
        return False
    warnings = market.get('analysisWarnings')
    if not isinstance(warnings, list) or len(warnings) != 2 or not all(isinstance(w, str) for w in warnings):
        return False
    a, b = 'Technikhistorie: veraltet – Stand: ', '15m: veraltet – Stand: '
    technical = next((w[len(a):] for w in warnings if w.startswith(a)), None)
    timeframe = next((w[len(b):] for w in warnings if w.startswith(b)), None)
    return bool(technical and technical == timeframe)

def positive(value):
    return not isinstance(value, bool) and isinstance(value, (int, float)) and math.isfinite(value) and value > 0


def product_model(value, direction):
    if value is None:
        return None
    if not isinstance(value, dict) or value.get('simpleSpotTurbo') is not True or value.get('referenceConfirmed') is not True or value.get('currency') not in ('EUR','CHF'):
        raise ValueError('Bestätigtes Gold-Spot-Turbo-Modell in EUR oder CHF fehlt')
    if value.get('direction') != direction or not re.fullmatch(r'[A-Z]{2}[A-Z0-9]{9}[0-9]', str(value.get('isin', ''))):
        raise ValueError('Produktidentität oder Trade-Richtung widersprüchlich')
    keys = ('bid','goldReference','fxReference','fxScenario','ratio','strike','ko','entry','quantity')
    if not all(positive(value.get(k)) for k in keys) or value['quantity'] % 1:
        raise ValueError('Produktreferenz unvollständig')
    if not all(isinstance(value.get(k),str) and 0<len(value[k])<=2000 for k in ('source','referenceAt')):
        raise ValueError('Produktquelle oder Referenzzeit fehlt')
    d = 1 if direction == 'LONG' else -1
    if d*(value['goldReference']-value['ko'])<=0:
        raise ValueError('Produktreferenz jenseits der KO-Barriere')
    return {k:value[k] for k in (*keys,'isin','direction','currency','source','referenceAt','simpleSpotTurbo','referenceConfirmed')}


def product_price(model, gold):
    if not model or not positive(gold):
        return None
    d = 1 if model['direction']=='LONG' else -1
    if d*(gold-model['ko'])<=0:
        return None
    price=model['bid']+d*model['ratio']*((gold-model['strike'])*model['fxScenario']-(model['goldReference']-model['strike'])*model['fxReference'])
    return price if positive(price) else None


def level_text(trade, gold):
    model=trade.get('product')
    price=product_price(model,gold)
    if model:
        return f"≈ {price:.4f} {model.get('currency','EUR')}/Stück (geschätzt) · Gold {gold:.2f} USD/oz" + (' · FX-Aktualisierung verzögert' if model.get('fxDelayed') else '') if price else 'Produktkurs nicht berechenbar (KO/Modellgrenze)'
    return f"{gold:.2f} USD/oz (Goldreferenz; Produktdaten fehlen)"


def product_profit_gap(model, gold, stop_gold):
    """Read-only gross comparison; not an executable quote or stop recommendation."""
    if not model or model.get('fxDelayed') is not False:
        return None
    current, stop = product_price(model, gold), product_price(model, stop_gold)
    entry, quantity = model.get('entry'), model.get('quantity')
    if not all(positive(v) for v in (current, stop, entry, quantity)):
        return None
    if stop >= current:
        return None
    return dict(current=current, stop=stop, entry=entry,
                grossNow=(current-entry)*quantity,
                grossAtStop=(stop-entry)*quantity,
                unprotected=current>entry and stop<=entry)


def config(value):
    value = value if isinstance(value, dict) else {}
    tf = value.get('timeframe', '15m')
    if tf not in ('5m', '15m', '1h'):
        raise ValueError('Ungültige Push-Zeitebene')
    result = {'timeframe': tf, 'trailAtr': 1.5, 'trade': None}
    if 'riskEnabled' in value:
        if type(value['riskEnabled']) is not bool:
            raise ValueError('Risiko-Schalter muss wahr oder falsch sein')
        result['riskEnabled'] = value['riskEnabled']
    if 'riskMarketEnabled' in value:
        if type(value['riskMarketEnabled']) is not bool:
            raise ValueError('Risiko-Markt-Schalter muss wahr oder falsch sein')
        result['riskMarketEnabled'] = value['riskMarketEnabled']
    mult = value.get('trailAtr', 1.5)
    if not positive(mult) or mult > 10:
        raise ValueError('Ungültiger ATR-Faktor')
    result['trailAtr'] = mult
    t = value.get('trade')
    if t is not None and not isinstance(t, dict):
        raise ValueError('Ungültige Trade-Einstellungen')
    if t and t.get('active') and not t.get('test'):
        if t.get('dir') not in ('LONG', 'SHORT') or not all(positive(t.get(k)) for k in ('entry', 'stop', 'initialRisk')):
            raise ValueError('Einstieg, Stop und Anfangsrisiko fehlen für Hintergrund-Push')
        if t.get('instrument') != 'XAU/USD':
            raise ValueError('Trade-Basiswert für Hintergrund-Push muss XAU/USD sein')
        if not isinstance(t.get('tradeId'), str) or not 1 <= len(t['tradeId']) <= 100:
            raise ValueError('Trade-ID fehlt für Hintergrund-Push')
        result['trade'] = {k: t.get(k) for k in ('tradeId', 'dir', 'entry', 'stop', 'initialRisk', 'target', 'instrument')}
        result['trade']['active'] = True
        personal = t.get('personalRisk')
        result['trade']['personalRisk'] = None
        if personal is not None:
            if not isinstance(personal, dict) or not positive(personal.get('account')) or not positive(personal.get('percent')) or personal['percent'] > 100:
                raise ValueError('Persönliche Risikoeinstellung ungültig')
            result['trade']['personalRisk'] = {'account': personal['account'], 'percent': personal['percent']}

        result['trade']['product'] = product_model(t.get('product'), t['dir'])
        if t.get('target') is not None and not positive(t['target']):
            raise ValueError('Ungültiges Kursziel')
    return result


def analyze(bundle, settings, *, priority=None, collector_observation=None):
    import diagnostic_history as history
    import uuid
    trace_id=history.trace(bundle)
    decision_id=uuid.uuid4().hex
    spots=bundle.get('spots') or {}
    bars=(bundle.get('history') or {}).get('bars_by_tf') or {}
    history.emit('input',trace_id,{**spots,'fetchedAt':bundle.get('fetched_at'),
        'counts':{tf:len(values) for tf,values in bars.items() if isinstance(values,list)}},decision_id)
    try:
        result=_analyze(bundle,settings,priority=priority,collector_observation=collector_observation)
    except Exception as exc:
        history.emit('analysis-failed',trace_id,{'timeframe':settings.get('timeframe','15m'),
            'errorType':type(exc).__name__},decision_id)
        raise
    history.emit('analysis',trace_id,{'timeframe':settings.get('timeframe','15m'),
        'purpose':'trade-monitor' if (settings.get('trade') or {}).get('active') else 'market-analysis',
        'result':result},decision_id)
    result['traceId']=trace_id
    result['decisionId']=decision_id
    # Only the existing held-position issuer poll populates this bounded cache.
    trade=settings.get('trade') or {}
    if trade.get('active') is True:
        result['observedProductQuote']=trade_protection_observation.read(
            trade.get('tradeId'),trade.get('product'),int(time.time()*1000))
        if result['observedProductQuote'] is None:
            try:
                if trade_monitor_open():
                    import snaptrade_bridge
                    result['observedProductQuote']=snaptrade_bridge.cached_holding_pair(trade.get('product'),int(time.time()*1000))
            except Exception:
                pass  # Optional existing cache; never block Gold/KO monitoring.
        if result['observedProductQuote'] is None:
            try:
                if trade_monitor_open():
                    from quote_runtime import peek_recent
                    product=trade.get('product') or {}
                    pair=trade_protection_observation.validated_pair(product,peek_recent(product.get('isin')),int(time.time()*1000))
                    if pair is not None:result['observedProductQuote']={**pair,'holdingObservation':True}
            except Exception:
                pass  # Read-only fallback from the existing bounded source cache.
        try:
            result['tradeTrendEvidence']=trade_protection_context.trend(bundle,trade.get('dir'),int(time.time()*1000))
        except (TypeError,ValueError,AttributeError,ArithmeticError):
            result['tradeTrendEvidence']={'phase':'insufficient-evidence','comparisonOnly':True,'affectsApproval':False}
    return result


def _analyze(bundle, settings, *, priority=None, collector_observation=None):
    started = time.monotonic()
    started_at = time.time()*1000
    payload = json.dumps({**settings, 'bundle': bundle})
    # One fresh process after SIGABRT, within the original ten-second budget.
    # The evaluator rechecks source freshness; no previous result is reused.
    for attempt in range(2):
        remaining = 10 - (time.monotonic() - started)
        if remaining <= 0:
            raise TimeoutError('Zeitlimit der Hintergrundanalyse erreicht')
        p = evaluator_runtime.run(['node', str(Path(__file__).with_name('background_analysis.js'))],
                           input=payload, text=True, capture_output=True, timeout=remaining,
                           priority=(0 if (settings.get('trade') or {}).get('active') else 1) if priority is None else priority)
        if p.returncode != -signal.SIGABRT or attempt:
            break
        print('BOB_ANALYSIS_RETRY signal=SIGABRT attempt=1', flush=True)
    if p.returncode:
        # The child reports only error metadata, never input/settings or quote payloads.
        try:
            error = json.loads(p.stderr)
            print('BOB_ANALYSIS_ERROR '+json.dumps(error, ensure_ascii=True), flush=True)
        except (ValueError, TypeError):
            print('BOB_ANALYSIS_ERROR exit='+str(p.returncode), flush=True)
        raise RuntimeError('Hintergrundanalyse fehlgeschlagen')
    result = json.loads(p.stdout)
    result.update(analysisRequestedAt=started_at,analysisCompletedAt=time.time()*1000)
    if priority == 2 and set(settings) == {'timeframe', 'learningPolicy'}:
        try:
            import candle_signal_receipt
            candle_signal_receipt.observe(payload, result, collector_observation)
        except Exception as exc:
            print('BOB_CANDLE_SIGNAL_CAPTURE error='+type(exc).__name__, flush=True)
    # Diagnostics must never alter or block an existing analysis result.
    try:
        import bob_diagnostics
        bob_diagnostics.observe_analysis(result, settings.get('timeframe', '15m'))
    except Exception:
        pass
    print('BOB_BACKGROUND_ANALYSIS ready='+str(result.get('ready'))+' priceFresh='+str(result.get('priceFresh'))+' duration_ms='+str(round((time.monotonic()-started)*1000)), flush=True)
    return result


def failed_analysis_market(bundle):
    """Preserve a genuine source clock when computation fails, without approving it."""
    from datetime import datetime
    at = None
    try:
        stamp = datetime.fromisoformat(bundle['spots']['spot_price_as_of'].replace('Z', '+00:00'))
        candidate = stamp.timestamp()*1000
        if stamp.tzinfo is not None and 0 < candidate <= time.time()*1000:
            at = candidate
    except (KeyError, TypeError, ValueError, AttributeError, OverflowError):
        pass
    return {'ready': False, 'priceFresh': False, 'analysisError': True, 'dataAt': at}


def fx_observation_at(value, now):
    """Only original timezone-aware clocks can support a current money warning."""
    if not isinstance(value, dict) or not positive(value.get('rate')):
        return None
    try:
        at = datetime.fromisoformat(value['fetchedAt'].replace('Z','+00:00'))
        if at.tzinfo is None:
            return None
        stamp = at.timestamp()*1000
        return stamp if 0 <= now-stamp <= 90000 and not value.get('error') else None
    except (KeyError, ValueError, TypeError, AttributeError, OverflowError):
        return None


def finalize_trade_calculation(state, settings, trade_enabled):
    """Use the final, same-trade monitoring state for all displayed distances.

    Analysis suggestions and incoming browser settings are not the persisted
    trailing stop or extended target. Keep the original source clock, and
    never treat a model plan as a confirmed broker order.
    """
    calculation = state.get('continuedCalculation')
    if not isinstance(calculation, dict):
        return
    requested = settings.get('trade') if trade_enabled else None
    trade = state.get('trade') or {}
    reference = calculation.get('price')
    if (not requested or trade.get('tradeId') != requested.get('tradeId')
            or trade.get('dir') != requested.get('dir')
            or not positive(reference) or not positive(trade.get('stop'))):
        for key in ('stopDistance', 'targetDistance', 'productEstimate', 'targetStatus'):
            calculation.pop(key, None)
        calculation['plan'] = None
        return
    sign = 1 if trade['dir'] == 'LONG' else -1
    stop, target = trade['stop'], trade.get('target')
    calculation['stopDistance'] = sign * (reference - stop)
    calculation['targetDistance'] = sign * (target-reference) if positive(target) else None
    calculation['targetStatus'] = ('unavailable' if not positive(target)
        else 'reached-or-obsolete' if sign * (target-stop) <= 0 or sign * (target-reference) <= 0
        else 'active')
    calculation['productEstimate'] = product_price(trade.get('product'), reference)
    plan = calculation.get('plan')
    if isinstance(plan, dict) and plan.get('tradeId') == trade['tradeId']:
        plan.update(stop=stop, target=target, computedAt=calculation.get('computedAt'))
    else:
        calculation['plan'] = None


def stop_warning_recovery(trade, phase, market, now, healthy):
    """Rearm after two distinct fresh clear observations, not every tick.

    This does not imply the broker stopped out, or that an alert was seen.
    A new stop crossing can warn again after a genuine recovery.
    """
    at = market.get('dataAt')
    if not (healthy and positive(at) and 0 <= now-at <= 60000):
        trade.pop('stopRecoveryAt', None)
        return
    if phase != 'clear':
        trade.pop('stopRecoveryAt', None)
        return
    if not trade.get('stopHitSent'):
        trade.pop('stopRecoveryAt', None)
        return
    previous = trade.get('stopRecoveryAt')
    if not positive(previous):
        trade['stopRecoveryAt'] = at
    elif at-previous > 90000:
        trade['stopRecoveryAt'] = at
    elif at > previous:
        trade.pop('stopHitSent', None)
        trade.pop('stopRecoveryAt', None)


def advance(previous, settings, market, general, trade_enabled, now=None, log=True):
    settings = copy.deepcopy(settings)
    model = (settings.get('trade') or {}).get('product')
    currency=(model or {}).get('currency','EUR')
    fx = (market.get('fxByCurrency') or {}).get(currency) or (market.get('fx') or {} if currency=='EUR' else {})
    now = int(time.time()*1000) if now is None else now
    fx_at = fx_observation_at(fx, now)
    if model:
        model['fxDelayed'] = fx_at is None
        if fx_at is not None:
            model['fxScenario'] = fx['rate']
    state = copy.deepcopy(previous or {})
    # A missing/closed observation must not relabel the previous review.
    prior_exit=state.pop('exitProtectionEvidence',None)
    state.pop('tradePause',None)
    if not general and not trade_enabled:
        state.pop('signalPending',None)
        state.pop('scenarioPending',None)
        state.pop('signalRearmPending',None)
        state.pop('trade', None)
        state.pop('continuedCalculation', None)
        state.pop('productProfitEvidence', None)
        state.pop('tradeTrendEvidence', None)
        return state, []
    events = []
    risk = market.get('risk')
    if not (settings.get('riskEnabled') is True or settings.get('riskMarketEnabled') is True):
        state.pop('risk', None)
    elif isinstance(risk, dict) and isinstance(risk.get('state'), dict):
        candidate = risk['state']
        checked = candidate.get('checkedAt')
        if positive(checked) and 0 <= now-checked <= 60000:
            state['risk'] = copy.deepcopy(candidate)
            for event in risk.get('events', []):
                data = event.get('data') or {}
                channel = data.get('kind')
                if not (positive(data.get('expiresAt')) and now < data['expiresAt']):
                    continue
                if channel == 'general' and general and settings.get('riskMarketEnabled', settings.get('riskEnabled')) is True and degiro_entry_allowed(now):
                    events.append(copy.deepcopy(event))
                elif channel == 'trade' and settings.get('riskEnabled') is True and trade_enabled and data.get('tradeId') == (settings.get('trade') or {}).get('tradeId'):
                    events.append(copy.deepcopy(event))
    def audit(kind, outcome, reason):
        history = state.setdefault('pushHistory', [])
        # Keep a bounded durable history without adding an entry every tick.
        if history and history[-1]['kind'] == kind and history[-1]['outcome'] == outcome and now-history[-1]['at'] < 300000:
            return
        history.append({'at': now, 'kind': kind, 'outcome': outcome, 'reason': reason})
        del history[:-50]
        if log:print('BOB_PUSH_DECISION '+json.dumps({'kind': kind, 'outcome': outcome, 'reason': reason[:160]}, ensure_ascii=True), flush=True)
    def add(kind, title, reason, channel='trade'):
        audit(kind, 'planned', reason[:160])
        product=(settings.get('trade') or {}).get('product') if channel=='trade' else None
        if product:
            reason=reason+' · '+product['isin']+' · Modellreferenz '+product['referenceAt']+'; verfügbarer Wechselkurs und gespeicherte Produktbedingungen. Kein bestätigter DEGIRO-Kurs.'
        events.append({'title': title, 'body': reason, 'tag': 'bob-background-'+channel,
                       'data': {'kind': channel, 'eventKind': kind, 'url': '/#trade' if channel=='trade' else '/', 'dataAt': market.get('dataAt'), 'generatedAt': now,
                                'analysisRequestedAt':market.get('analysisRequestedAt'), 'analysisCompletedAt':market.get('analysisCompletedAt'),
                                'expiresAt': now+180000, 'tradeId': (settings.get('trade') or {}).get('tradeId'),
                                'direction': market.get('direction') if kind in ('signal-change','market-scenario') else None,
                                'signalBarAt': market.get('analysisBarAt') if kind in ('signal-change','market-scenario') else None}})
    # Market closure is a third status, not a source outage or a fresh quote.
    # Keep the last genuine timestamp and do not hide failures already seen while open.
    raw_healthy = market.get('ready') is True and market.get('priceFresh') is True
    previous_state = previous or {}
    last_data_at = market.get('dataAt')
    if not positive(last_data_at):
        last_data_at = (state.get('lastAnalysis') or {}).get('dataAt')
    market_closed = (weekend_quote_at_close(now, last_data_at) and
                     (previous_state.get('dataStatus') == 'closed' or
                      previous_state.get('healthy', True) is not False))
    healthy = raw_healthy and not market_closed
    # Suppress only the general, expected XAU/USD candle-gap notification
    # during the daily 17:00 New York rollover. Require a fresh spot clock,
    # a near-close analysis candle and no previously announced outage.
    # Active-trade alerts and actual failures remain on the normal path.
    routine_pause = (general and not (trade_enabled and settings.get('trade'))
                     and not raw_healthy and market.get('priceFresh') is True
                     and market.get('analysisError') is not True
                     and daily_gold_rollover_pause(now, market.get('analysisBarAt'), last_data_at)
                     and (previous_state.get('dataStatus') == 'rollover' or
                          previous_state.get('announcedHealthy', True) is not False))
    reopening_wait = (general and not settings.get('trade') and not raw_healthy
                     and daily_gold_reopening_wait(now, market, previous_state))
    # Keep computing with the last usable observations, without renewing their clocks.
    snapshot = state.get('lastAnalysis') or {}
    if positive(market.get('price')) and positive(market.get('dataAt')) and market['dataAt'] <= now:
        snapshot = {**snapshot, **{key: copy.deepcopy(market.get(key)) for key in
                    ('price', 'dataAt', 'analysisBarAt', 'score', 'atr', 'macd', 'signal', 'analysisSnapshot', 'trendContext', 'continuedPlan', 'entryPlanState', 'entryPreparation', 'analysisRequestedAt', 'analysisCompletedAt') if market.get(key) is not None}}
        state['lastAnalysis'] = snapshot
    calculation = {'available': bool(snapshot), 'stale': not healthy, 'marketClosed': market_closed, 'computedAt': now,
                   'dataAt': snapshot.get('dataAt'), 'price': snapshot.get('price'),
                   'score': snapshot.get('score'), 'analysisBarAt': snapshot.get('analysisBarAt'),
                   'plan': copy.deepcopy(snapshot.get('continuedPlan'))}
    # The trading thresholds are finalized below, after trailing/extension.
    state['continuedCalculation'] = calculation
    def result():
        finalize_trade_calculation(state, settings, trade_enabled)
        actual=state.get('trade') or {}
        requested=settings.get('trade') or {}
        if trade_enabled and actual.get('tradeId')==requested.get('tradeId') and actual.get('product'):
            previous_evidence=state.get('productProfitEvidence') or {}
            if previous_evidence.get('tradeId')!=actual.get('tradeId'):
                previous_evidence={}
            pair=market.get('observedProductQuote')
            # A fallback must not reset a dedicated same-source peak every
            # time the normal 120s poll's 90s freshness window closes.
            if (isinstance(pair,dict) and pair.get('holdingObservation') is True
                and previous_evidence.get('source') and previous_evidence['source']!=pair.get('source')):
                pair=None
            observed=trade_protection_observation.evidence(actual['product'],pair,previous_evidence,now)
            if observed is not None:
                state['productProfitEvidence']={**observed,'tradeId':actual['tradeId']}
                urgency=trade_exit_quality.product_urgency(observed,previous_evidence,state.get('exitProtectionEvidence'),now)
                if (urgency or observed.get('givebackAlert') and healthy) and trade_monitor_open(now):
                    c=actual['product']['currency']
                    add('product-giveback', 'TRADE-WARNUNG · Erheblicher beobachteter Gewinnrückgang' if urgency else 'TRADE-HINWEIS · Beobachteter Gewinnrückgang',
                        f"Originaler Anbieter-Geldkurs {observed['bid']:.4f} {c}: beobachteter Bruttogewinn {observed['profitGross']:+.2f} {c}, "
                        f"Höchststand {observed['peakGross']:+.2f} {c}, Rückgang {observed['givebackGross']:.2f} {c}. "
                        + ('Goldanalyse nicht aktuell; nur Produktbeobachtung. ' if not healthy else '')
                        + 'Aktuellen DEGIRO-Kurs, Kosten und vorhandenen Stop selbst prüfen. Keine Netto- oder Ausführungsbestätigung.')
                    events[-1]['data']['productQuoteAt']=observed.get('dataAt')
                    if urgency:
                        state['productProfitEvidence'].update(urgentPeakAt=observed['peakAt'],warnedPeakAt=observed['peakAt'])
                        events[-1]['data']['protectionUrgency']=urgency
                elif observed.get('givebackAlert'):
                    state['productProfitEvidence'].update(givebackAlert=False,warnedPeakAt=previous_evidence.get('warnedPeakAt'))
            else:
                state.pop('productProfitEvidence',None)
        else:
            state.pop('productProfitEvidence',None)
        if trade_enabled and requested.get('active') and actual.get('tradeId')==requested.get('tradeId'):
            state['tradeTrendEvidence']=market.get('tradeTrendEvidence') or {'phase':'insufficient-evidence','comparisonOnly':True,'affectsApproval':False}
        else:
            state.pop('tradeTrendEvidence',None)
        return state, present_events(events, settings, market)
    channel = 'trade' if trade_enabled and settings.get('trade') else 'general'
    # Market closure does not produce a stale/recovery push. On reopening,
    # freshness is checked as usual and a persistent outage still alerts.
    if market_closed:
        state['announcedHealthy'] = True
        state.pop('healthPending', None)
        state['dataStatus'] = 'closed'
        state.pop('rolloverPrecloseHealthy', None)
    elif routine_pause:
        if previous_state.get('dataStatus') != 'rollover':
            # A process starting during the pause lacks prior healthy proof.
            prior = (previous_state.get('lastAnalysis') or {}).get('analysisSnapshot') or {}
            state['rolloverPrecloseHealthy'] = bool(previous_state.get('healthy') is True
                and previous_state.get('announcedHealthy') is True
                and isinstance(prior, dict)
                and prior.get('timeframe') == '15m'
                and prior.get('inputSource') == 'biquote · XAU/USD Broker/MT5'
                and prior.get('lastInputOpenTime') == market.get('analysisBarAt'))
            audit('data-rollover', 'suppressed',
                  'Reguläre XAU/USD-Kerzenpause; frischer Spot-Nachweis, keine Push-Aktion')
        state['announcedHealthy'] = True
        state.pop('healthPending', None)
        state['dataStatus'] = 'rollover'
    elif reopening_wait:
        if previous_state.get('dataStatus') != 'reopening':
            audit('data-reopening', 'suppressed', 'Erste reguläre 15m-Schlusskerze noch nicht fällig; Analyse bleibt veraltet')
        state['announcedHealthy'] = True
        state.pop('healthPending', None)
        state['dataStatus'] = 'reopening'
    else:
        state.pop('rolloverPrecloseHealthy', None)
        if previous_state.get('dataStatus') in ('closed', 'rollover', 'reopening') and healthy:
            state['announcedHealthy'] = True
            state.pop('healthPending', None)
        # Notification debounce never makes unhealthy data eligible for analysis.
        announced = state.setdefault('announcedHealthy', state.get('healthy', True))
        pending = state.get('healthPending')
        if healthy == announced:
            state.pop('healthPending', None)
        elif not pending or pending['value'] != healthy:
            state['healthPending'] = {'value': healthy, 'since': now, 'count': 1, 'checkedAt': now}
        elif now-pending['checkedAt'] >= 25000:
            pending.update(count=pending['count']+1, checkedAt=now)
        pending = state.get('healthPending')
        confirmed = pending and pending['count'] >= (2 if healthy else 3) and now-pending['since'] >= (30000 if healthy else 60000)
        if healthy != announced and not confirmed:
            audit('data-status', 'suppressed', 'Statuswechsel noch nicht mehrfach bestätigt')
        if confirmed:
            if not healthy:
                reason = ('Die Hintergrundanalyse ist fehlgeschlagen. Bob rechnet mit dem letzten verfügbaren Datenstand weiter, sofern vorhanden; keine aktuelle Marktbestätigung.'
                          if market.get('analysisError') else 'Aktualität oder zeitliche Abstimmung der vorhandenen Markt-/Analysedaten nicht bestätigt. Berechnung mit vorhandenen Werten läuft weiter; Überwachung eingeschränkt.')
                # A fresh quote is not a fresh technical analysis. Explain the
                # recorded evaluator cause without suppressing a real outage.
                if (market.get('analysisError') is not True
                        and market.get('priceFresh') is True and market.get('ready') is not True):
                    detail = market.get('decisionReason')
                    if isinstance(detail, str) and detail.strip():
                        reason = ('Gold-Spot aktuell; technische Analyse eingeschränkt: '
                                  + ' '.join(detail.split())[:240]
                                  + '. Berechnung mit vorhandenen Werten läuft weiter.')
                title = 'DATENSTATUS · Berechnung mit veralteten Werten'
                # An exchange holiday is contextual evidence, not proof that
                # this broker's candle feed is closed. Preserve stale status,
                # alert delivery, original clocks and all analysis gates.
                if (market.get('analysisError') is not True
                        and market.get('priceFresh') is True and market.get('ready') is not True
                        and isinstance(market.get('decisionReason'), str)
                        and 'veraltet' in market['decisionReason'].casefold()):
                    from market_session_calendar import advisory
                    holiday = advisory(datetime.fromtimestamp(now / 1000, ZoneInfo('Europe/Zurich')))
                    if holiday:
                        title = 'DATENSTATUS · Kerzen veraltet / Feiertag'
                        reason = (holiday['name'] + ': Sonderhandelszeiten möglich; '
                                  'Handelsschluss der Kerzenquelle nicht bestätigt. ' + reason)
                add('data-unavailable', title, reason, channel)
            else:
                # A recovered data feed is a state transition, not an actionable push.
                # Preserve the durable health state and audit trail silently.
                audit('data-recovered', 'suppressed', 'Aktuelle Daten wieder vorhanden; kein Wiederaufnahme-Push')
            state['announcedHealthy'] = healthy
            state.pop('healthPending', None)
        state['dataStatus'] = 'active' if healthy else 'unavailable'
    state['healthy'] = healthy
    direction = market.get('direction', 'NEUTRAL') if healthy else 'NEUTRAL'
    mtf = market.get('mtf', 'NEUTRAL') if healthy else 'NEUTRAL'
    # A market-based early warning is a separate, advisory-only event.
    # Require an independently clocked CLOSED 5m signal bar, a fresh shared
    # spot observation, no already-confirmed main direction, and no weekend.
    # Persist the last notified candle in the existing per-device push state;
    # delivery failure already prevents the state from being committed.
    warning = market.get('earlyWarning')
    active_warning = (
        general and healthy and not market_closed
        and (market.get('session') or {}).get('entryAllowed') is True
        and isinstance(warning, dict)
        and warning.get('version') == 'early-warning-v2'
        and warning.get('monitoring') is True
        and warning.get('available') is True
        and warning.get('comparisonOnly') is True
        and warning.get('affectsApproval') is False
        and warning.get('state') == 'active'
        and warning.get('direction') in ('LONG', 'SHORT')
        and warning.get('direction') != direction
        and positive(warning.get('signalBarAt'))
        and positive(warning.get('checkedAt'))
        and positive(warning.get('expiresAt'))
        and positive(market.get('dataAt'))
        and 0 <= now-warning['signalBarAt'] <= 300000
        and 0 <= now-warning['checkedAt'] <= 90000
        and warning['signalBarAt'] <= market['dataAt'] + 300000
        and now < warning['expiresAt']
    )
    last_warning = state.get('earlyWarningSent')
    if active_warning:
        side = warning['direction']
        bar_at = warning['signalBarAt']
        # At most one notification per signal candle. Only a different side
        # may bypass the 30-minute same-side noise limit.
        recent_same = (isinstance(last_warning, dict)
                       and last_warning.get('direction') == side
                       and type(last_warning.get('sentAt')) in (int,float)
                       and 0 <= now-last_warning['sentAt'] < 1800000)
        previously_sent = isinstance(last_warning, dict) and (
            last_warning.get('direction') == side
            and last_warning.get('signalBarAt') == bar_at)
        if not recent_same and not previously_sent:
            add('early-warning', 'FRÜHWARNUNG · '+side,
                'Gold: '+side+'-Frühimpuls auf geschlossener 5m-Kerze beobachtet. '
                'Hauptsignal noch nicht in dieser Richtung bestätigt. '
                'Nur Marktbeobachtung, keine Produktfreigabe oder Order.', 'general')
            e = events[-1]
            e['tag'] = 'bob-early-warning-'+side.lower()+'-'+str(int(bar_at))
            e['data'].update(direction=side, signalBarAt=bar_at,
                             warningState='active', comparisonOnly=True,
                             affectsApproval=False,
                             expiresAt=min(warning['expiresAt'],now+180000))
            state['earlyWarningSent'] = {
                'direction':side, 'signalBarAt':bar_at, 'sentAt':now}
    elif (general and healthy and isinstance(last_warning,dict)
          and isinstance(warning,dict) and warning.get('version')=='early-warning-v2'
          and warning.get('state')=='withdrawn'
          and warning.get('signalBarAt')==last_warning.get('signalBarAt')
          and not last_warning.get('withdrawn')):
        # Only withdraw an actually delivered warning; never invent a
        # withdrawal when the source is unavailable or simply expires.
        add('early-warning-withdrawn','FRÜHWARNUNG · zurückgenommen',
            'Der zuvor gemeldete '+last_warning['direction']+
            '-Frühimpuls wurde durch einen geschlossenen Gegenkurs '
            'zurückgenommen. Keine Trade-Entwarnung.', 'general')
        events[-1]['data'].update(comparisonOnly=True,affectsApproval=False)
        last_warning['withdrawn']=True
    # Timeliness applies only to newly suggested entries, not risk alerts
    # or ongoing monitoring of a real position.
    timing = market.get('entryTimingGate')
    timing_allowed = not isinstance(timing, dict) or timing.get('allowed') is True
    plan_state = market.get('entryPlanState')
    plan_ready = not isinstance(plan_state,dict) or plan_state.get('state') == 'ready'
    timely = timing_allowed and plan_ready
    entry_session = (market.get('session') or {}).get('entryAllowed', True)
    # Rearm only after a genuine, stable neutral phase with a second source
    # observation. Data outages, night mode and learned-filter vetoes are not
    # new market regimes, and must not cause repeat messages on recovery.
    neutral = (general and healthy and entry_session and direction == 'NEUTRAL'
               and market.get('baseDirection','NEUTRAL') == 'NEUTRAL')
    neutral_pending = state.get('signalRearmPending')
    if neutral and positive(market.get('dataAt')) and 0<=now-market['dataAt']<=60000:
        if not isinstance(neutral_pending,dict):
            state['signalRearmPending']={'since':now,'dataAt':market['dataAt']}
        elif now-neutral_pending['since']>=30000 and market['dataAt']>neutral_pending['dataAt']:
            state['notifiedDirection']='NEUTRAL'
            state['scenarioNotified']='NEUTRAL'
    else:
        state.pop('signalRearmPending',None)
    # Confirmed direction and executable entry timing are different events.
    # A scenario is informational; it never changes the plan, gates or orders.
    scenario_source = (positive(market.get('dataAt')) and 0<=now-market['dataAt']<=60000
                       and positive(market.get('analysisBarAt')) and 300000<=now-market['analysisBarAt']<=600000)
    scenario_allowed = (general and healthy and entry_session and scenario_source
                        and direction in ('LONG','SHORT') and not timely)
    if scenario_allowed and direction != state.get('scenarioNotified'):
        pending=state.get('scenarioPending')
        if not isinstance(pending,dict) or pending.get('direction')!=direction:
            state['scenarioPending']={'direction':direction,'since':now,'dataAt':market['dataAt']}
        elif now-pending['since']>=30000 and market['dataAt']>pending['dataAt']:
            reason=(timing.get('reason') if isinstance(timing,dict) and not timing_allowed else
                    plan_state.get('reason') if isinstance(plan_state,dict) else None)
            add('market-scenario','SZENARIO · '+direction,
                'Gold: '+direction+'-Richtung bestätigt. Einstieg noch gesperrt: '+
                str(reason or 'Kein gültiger Einstiegsplan')[:220]+
                '. Marktinformation, keine Einstiegs- oder Produktfreigabe.','general')
            events[-1]['data'].update(comparisonOnly=True,affectsApproval=False)
            state['scenarioNotified']=direction
            state.pop('scenarioPending',None)
    else:
        state.pop('scenarioPending',None)
    if general and healthy and (market.get('session') or {}).get('entryAllowed', True) and not timely:
        state.setdefault('notifiedDirection', 'NEUTRAL')
        state.pop('signalPending', None)
        entry_reason=((timing or {}).get('reason') if not timing_allowed else (plan_state or {}).get('reason'))
        audit('late-entry', 'suppressed', 'ABWARTEN: '+str(entry_reason or 'Einstiegsplan nicht geprüft')[:120])
    if general and healthy and timely and (market.get('session') or {}).get('entryAllowed', True):
        notified = state.setdefault('notifiedDirection', 'NEUTRAL')
        pending = state.get('signalPending')
        if direction not in ('LONG', 'SHORT') or direction == notified:
            state.pop('signalPending', None)
        elif not pending or pending['direction'] != direction:
            # The actual shared analysis already verified two distinct closed
            # 1m follow-through candles beyond the prepared 5m setup. Do not
            # impose another 30s delay, but only with a current source-clocked
            # non-extended Gold timing check. No product/broker approval.
            fast=(market.get('entryTiming')=='two-minute-follow-through-v1'
                  and isinstance(timing,dict) and timing.get('allowed') is True
                  and positive(market.get('dataAt')))
            if fast:
                add('signal-change', 'EINSTIEG · '+direction,
                    'Früh bestätigtes '+direction+' (zwei geschlossene 1m-Kerzen) · MTF '+mtf+
                    '. Einstiegsfenster aktuell; keine Produktfreigabe.', 'general')
                state['notifiedDirection']=direction
                state['scenarioNotified']=direction
                state.pop('signalPending',None)
            else:
                state['signalPending'] = {'direction': direction, 'since': now, 'dataAt': market.get('dataAt')}
                audit('signal-change', 'suppressed', 'Richtung wartet auf erneute aktuelle Bestätigung')
        elif now-pending['since'] >= 30000 and positive(market.get('dataAt')) and market['dataAt'] != pending['dataAt']:
            add('signal-change', 'EINSTIEG · '+direction, 'Neuer Einstieg: '+direction+' bestätigt · MTF '+mtf+'. Keine Produktfreigabe.', 'general')
            state['notifiedDirection'] = direction
            state['scenarioNotified'] = direction
            state.pop('signalPending', None)
        # MTF confirmation is included in the direction message, never a second alert.
    else:
        state.pop('signalPending', None)
    if healthy:
        state.update(direction=direction, mtf=mtf)
    t = settings.get('trade') if trade_enabled else None
    if not t:
        state.pop('trade', None)
        return result()
    # Learned filters govern new entries only; preserve reversal/exit monitoring.
    direction = market.get('baseDirection', direction) if healthy else 'NEUTRAL'
    old = state.get('trade', {})
    if old.get('tradeId') != t['tradeId']:
        old = {**t, 'stage': 0}
    # Never loosen a previously suggested model stop on a stale browser sync.
    old['stop'] = max(old['stop'], t['stop']) if t['dir']=='LONG' else min(old['stop'], t['stop'])
    old['product'] = t.get('product')
    if positive(t.get('target')):
        prior_target=old.get('target')
        old['target'] = (max if t['dir']=='LONG' else min)(prior_target or t['target'], t['target'])
        if positive(prior_target) and old['target']!=prior_target:
            # A genuinely extended plan has a different target crossing.
            # A stale/less protective client cannot reset the checkpoint.
            old['targetSent']=False
    state['trade'] = old
    session = market.get('session') or {}
    if session.get('closeReminder') and session.get('date') and old.get('intradayEndDate') != session['date']:
        add('intraday-end', 'INTRADAY · Tagesende', 'Bobs Tagesende-Zeit 21:45 (Zürich) ist erreicht; regulär noch höchstens 15 Minuten bis Ende von Bobs 22:00-Überwachungsfenster. Offene Position, tatsächliche Produkt-Handelszeit und Stop bei DEGIRO prüfen; Handelszeit kann früher enden. Keine automatische Order.')
        old['intradayEndDate'] = session['date']
        events[-1]['tag'] = 'bob-intraday-end-' + t['tradeId']
    if market_closed or not market.get('priceFresh') or not positive(market.get('price')):
        old.pop('stopRecoveryAt', None)
        return result()
    p, stop, entry, risk = market['price'], old['stop'], t['entry'], t['initialRisk']
    personal, model = t.get('personalRisk'), t.get('product')
    # Shared KO proximity guard for Bob's real-position advisory push, not
    # merely the automated paper portfolios. Trade remains user-controlled.
    # A fresh, source-clocked XAU/USD price and a verified Spot model are
    # mandatory: never compare a Gold Future KO level with Spot.
    market_at = market.get('dataAt')
    if model and raw_healthy and positive(market_at) and 0 <= now-market_at <= 60000:
        guard = ko_protection.assess(p, model['ko'], t['dir'], market.get('atr'))
        old['koProtection'] = guard
        level = guard['level']
        previous_level = old.get('koAlertLevel')
        if level in ('warning', 'critical') and level != previous_level:
            text = (f"KO-Abstand {guard['distancePct']:.2f}% / "
                    + (f"{guard['atrMultiple']:.2f} ATR. " if guard['atrMultiple'] is not None else "ATR nicht bestätigt. ")
                    + f"Schutzmarke Gold ≈ {guard['protectiveStopGold']:.2f} USD/oz. "
                    + "Produkt-Geldkurs, KO-Status und eigenen Stop-Loss bei DEGIRO prüfen. "
                    + "Kein automatischer Verkauf und keine garantierte Ausführung.")
            add('ko-risk-critical' if level == 'critical' else 'ko-risk-warning',
                'TRADE-WARNUNG · KO-Gefahr' if level == 'critical' else 'TRADE-HINWEIS · KO-Abstand', text)
        old['koAlertLevel'] = level
    if model and (p <= model['ko'] if t['dir']=='LONG' else p >= model['ko']) and not old.get('koSent'):
        add('ko-hit', 'TRADE-WARNUNG · KO-Barriere erreicht', 'Goldreferenz erreicht die gespeicherte KO-Barriere. Produktstatus bei DEGIRO prüfen; kein bestätigter Emittentenstatus.')
        old['koSent'] = True
    if personal and model:
        budget = personal['account'] * personal['percent'] / 100
        estimated = product_price(model, p)
        conversion=1.0 if model.get('currency')=='EUR' and fx_at is not None else None
        if model.get('currency')=='CHF':
            eur=(market.get('fxByCurrency') or {}).get('EUR') or {}
            eur_at=fx_observation_at(eur, now)
            if fx_at is not None and eur_at is not None and abs(eur_at-fx_at)<=90000:
                conversion=eur['rate']/fx['rate']
        if conversion is None:
            audit('personal-risk', 'suppressed', 'Aktueller Wechselkurs für monetäre Modellwarnung fehlt; Gold-Stop/KO separat überwachen')
        marker = [personal['account'], personal['percent'], model['entry'], model['quantity']]
        if estimated is not None and conversion is not None and (model['entry'] - estimated) * model['quantity'] * conversion >= budget and old.get('personalRiskSent') != marker:
            loss = (model['entry'] - estimated) * model['quantity'] * conversion
            add('personal-risk', 'Persönliche Verlustgrenze erreicht',
                f"Berechneter Verlust ≈ {loss:.2f} EUR; Risikobudget {budget:.2f} EUR ({personal['percent']:g}% von {personal['account']:g} EUR). Ohne Gebühren. Position prüfen; kein automatischer Verkauf.")
            events[-1]['tag'] = 'bob-personal-risk-' + t['tradeId']
            old['personalRiskSent'] = marker

    main_trend = market.get('trendContext') or {}
    trend_intact = healthy and main_trend.get('available') is True and main_trend.get('intact') is True and main_trend.get('direction') == t['dir']
    long = t['dir']=='LONG'
    reached = p<=stop if long else p>=stop
    near = max((market.get('atr') or 0)*.25, 1)
    phase = 'hit' if reached else 'near' if abs(p-stop)<=near else 'clear'
    stop_warning_recovery(old, phase, market, now, healthy)
    send_hit = reached and not old.get('stopHitSent')
    send_near = phase == 'near' and phase != old.get('stopPhase') and now-old.get('stopNearAt', -300000) >= 300000 and not old.get('stopHitSent')
    if send_hit or send_near:
        add('stop-'+phase, 'TRADE-WARNUNG · '+('Stop erreicht' if reached else 'Stop wird knapp'), f"{t['dir']} · Modell-Stop {level_text(t,stop)}. Position prüfen.")
        if reached:
            old['stopHitSent'] = True
        else:
            old['stopNearAt'] = now
    old['stopPhase'] = phase
    target = old.get('target')
    target_hit = positive(target) and (p>=target if long else p<=target)
    if target_hit and not old.get('targetSent'):
        add('target', 'TRADE-WARNUNG · Ziel erreicht', f"{t['dir']} · Ziel {level_text(t,target)} anhand Goldreferenz erreicht. {('Haupttrend intakt: Fortsetzung mit geschütztem Stop prüfen.' if trend_intact else 'Fortsetzung nicht bestätigt: Gewinnschutz und Stop prüfen; kein automatischer Ausstieg.')}")
        old['targetSent'] = True
    if healthy and not trend_intact and direction in ('LONG','SHORT') and direction != t['dir'] and direction != old.get('opposite'):
        add('reversal', 'TRADE-WARNUNG · Richtungswechsel', f"Bestätigtes {direction}-Signal gegen deinen {t['dir']}-Trade. Schließen prüfen.")
        old['opposite'] = direction
    elif healthy and direction == t['dir']:
        old['opposite'] = None
    if reached or not healthy:
        return result()
    if model and not old.get('initialPlanSent') and product_price(model, stop) is not None and product_price(model, old.get('target')) is not None:
        add('initial-stop', 'TRADE-PLAN · Stop und Ziel', f"Stop: {level_text(t,stop)} · Ziel: {level_text(t,old['target'])}. Initialer Überwachungsplan; bei DEGIRO selbst eintragen.")
        old['initialPlanSent'] = True
    r = (p-entry if long else entry-p)/risk
    stage = 2 if r>=2 else 1.5 if r>=1.5 else 1 if r>=1 else 0
    desired = stop
    if stage > old.get('stage',0):
        lock = 1 if stage>=2 else .5 if stage>=1.5 else 0
        level = entry+risk*lock if long else entry-risk*lock
        desired = max(stop,level) if long else min(stop,level)
        old['stage'] = stage
    candidate = market.get('suggestedStop')
    if positive(candidate) and (candidate<p if long else candidate>p):
        desired = max(desired,candidate) if long else min(desired,candidate)
    exit_review=trade_exit_quality.unavailable()
    if t.get('active') and trade_monitor_open(now):
        try:
            exit_review=trade_exit_quality.assess(t,market,prior_exit,now)
        except (TypeError,ValueError,AttributeError,ArithmeticError):
            pass
    state['exitProtectionEvidence']=exit_review
    adaptive=exit_review.get('candidateGoldStop')
    if positive(adaptive) and (adaptive<p if long else adaptive>p):
        tightened=max(desired,adaptive) if long else min(desired,adaptive)
        if tightened!=desired:
            desired=tightened
            exit_review['modelStopChanged']=True
    exit_review['modelStopGold']=desired
    notified_stop = old.get('notifiedStop', stop)
    change = abs(desired-notified_stop)
    minimum = max((market.get('atr') or 0)*.25, risk*.1, .01)
    urgent_change=change>=minimum and trade_exit_quality.urgent_stop(t,market,exit_review,old,desired,notified_stop,now)
    if change >= minimum and (now-old.get('stopUpdateAt', -300000) >= 300000 or urgent_change):
        add('profit-protection' if stage else 'trailing-stop', 'TRADE-WARNUNG · Stop nachziehen', f"{t['dir']} · Neuer Modell-Stop {level_text(t,desired)} (zuletzt gemeldet {level_text(t,notified_stop)}); {r:.1f}R (Goldplan). Bei DEGIRO selbst anpassen.")
        old.update(notifiedStop=desired, stopUpdateAt=now)
        if urgent_change:
            old.update(urgentStopAt=now,urgentStopBarAt=exit_review['minuteCloseAt'])
            events[-1]['data']['protectionUrgency']='material-model-stop-tightening'
    elif change > .0001:
        audit('trailing-stop', 'suppressed', 'Änderung zu klein oder letzte Meldung weniger als fünf Minuten her')
    old.setdefault('notifiedStop', stop)
    if abs(desired-stop)>.0001:
        old['stop'] = desired
    # Extend only after the old objective is reached and a new closed bar confirms continuation.
    candidate = market.get('suggestedTarget')
    bar = market.get('analysisBarAt')
    macd, signal = market.get('macd'), market.get('signal')
    strong = (direction==t['dir'] and mtf==t['dir'] and
              isinstance(macd,(int,float)) and isinstance(signal,(int,float)) and
              (macd>=signal and market.get('score',0)>=70 if long else macd<=signal and market.get('score',100)<=30))
    strong = (main_trend.get('phase') == 'CONTINUATION') if trend_intact else strong
    target_plan = market.get('suggestedTargetPlan') or {}
    if target_hit and strong and target_plan.get('entrySuitable') is not False and positive(candidate) and positive(bar) and bar>old.get('targetBarAt',0):
        step=max(risk*.5, (market.get('atr') or 0)*.5)
        beyond = candidate>=max(p,target)+step if long else candidate<=min(p,target)-step
        if beyond:
            old.update(target=candidate,targetSent=False,targetBarAt=bar)
            add('target-extension','TRADE-PLAN · Ziel erreicht – neues Ziel',
                f"{t['dir']} · Bisheriges Ziel erreicht. Neues Ziel {level_text(t,candidate)}; Stop {level_text(t,old['stop'])}. {('Haupttrend-Fortsetzung durch geschlossene Kerze bestätigt' if trend_intact else 'Richtung, MTF und Momentum weiter bestätigt')}. Vorschlag bei DEGIRO selbst übernehmen. {target_plan.get('warning','')}")
    # The initial Gold-R threshold is not a product-profit threshold.
    # Evaluate after the existing stop update, so we never warn about a stop
    # which this same cycle has already protected. No live stop mutation here.
    if model and fx_at is not None and positive(market_at) and 0 <= now-market_at <= 60000:
        gap = product_profit_gap(model,p,old['stop'])
        if gap is not None:
            if gap['unprotected'] and not old.get('productProfitGapWarned'):
                c = model['currency']
                add('product-profit-gap', 'TRADE-WARNUNG · Modellgewinn ungeschützt',
                    f"Modellkurs {gap['current']:.4f} {c}, Stop {gap['stop']:.4f} {c}; "
                    f"Brutto aktuell {gap['grossNow']:+.2f} {c}, am Modellstop {gap['grossAtStop']:+.2f} {c}. "
                    f"Brutto-Einstand {gap['entry']:.4f} {c} je Stück, ohne Kosten. "
                    "Tatsächlichen Geldkurs und vorhandenen Verkaufsstopp selbst prüfen. "
                    "Kein bestätigter Netto-Gewinnschutz oder neuer Ordervorschlag.")
                old['productProfitGapWarned'] = True
            elif not gap['unprotected']:
                old.pop('productProfitGapWarned',None)
    estimated_now=product_price(t.get('product'),p)
    product_in_profit=not t.get('product') or (estimated_now is not None and estimated_now>t['product']['entry'])
    weak = not trend_intact and (main_trend.get('phase') == 'WEAKENING' or mtf != t['dir'] or (market.get('score',50)<65 if long else market.get('score',50)>35))
    # Earlier advisory within the existing profit-weak notification group.
    # The short-frame condition is not a confirmed reversal or entry signal.
    early=exit_review.get('earlyOpposition') is True and r>=.5
    if exit_review.get('shortFramesRecovered') is True:
        old.pop('earlyOppositionNotified',None)
    standard=weak and r>=1 and product_in_profit
    if early and not old.get('earlyOppositionNotified') and not old.get('weak') and now-old.get('earlyOppositionAt',-300000)>=300000:
        add('profit-weak','TRADE-HINWEIS · Frühe Gegenbewegung',
            f"{t['dir']} · Geschlossene 1m/5m-Kerzen gegen den Trade; kein bestätigter Trendwechsel. Goldmodell {r:.1f}R; Stop/Position und Original-Geldkurs selbst prüfen.")
        events[-1]['data'].update(signalBarAt=exit_review['rangeAt'],comparisonOnly=True,affectsApproval=False)
        old.update(earlyOppositionNotified=True,earlyOppositionAt=now)
    elif standard and not old.get('weak'):
        add('profit-weak', 'TRADE-WARNUNG · Gewinn schützen', f"{t['dir']} · Aktueller Modell-Stop {level_text(t,old['stop'])}. Momentum schwächer bei {r:.1f}R (Goldplan). Stop/Position prüfen.")
        if early:old.update(earlyOppositionNotified=True,earlyOppositionAt=now)
    elif early and old.get('weak'):
        old['earlyOppositionNotified']=True
    old['weak'] = standard or (early and bool(old.get('earlyOppositionNotified')))
    return result()




def present_events(events, settings, market):
    """Presentation only: retain triggers/checkpoints, combine compatible messages."""
    events = copy.deepcopy(events)
    kinds = {e['data']['eventKind'] for e in events}
    if 'target-extension' in kinds:
        events = [e for e in events if e['data']['eventKind'] != 'target']
    trade = settings.get('trade')
    trend = market.get('trendContext') or {}
    for event in events:
        if event['data']['eventKind'] == 'signal-change' and trade:
            intact = trend.get('available') and trend.get('intact') and trend.get('direction') == trade['dir']
            event['body'] += ' Dein '+trade['dir']+'-Trade: '+('Haupttrend intakt.' if intact else 'Bestand separat prüfen; Einstiegssignal ist kein automatischer Ausstieg.')
    return events


def notification_batches(events):
    """Existing alerts first; separate optional risk alerts for device opt-out."""
    ordinary = [e for e in events if e.get('data', {}).get('riskOnly') is not True]
    risk = [e for e in events if e.get('data', {}).get('riskOnly') is True]
    risk_trade = [e for e in risk if e['data'].get('kind') == 'trade']
    risk_general = [e for e in risk if e['data'].get('kind') == 'general']
    return [group for group in (ordinary, risk_trade, risk_general) if group]


def compose_events(events):
    """Urgent action first; advisory plans never compete with an exit warning."""
    priority = {'ko-hit': 0, 'stop-hit': 1, 'personal-risk': 2, 'reversal': 3,
                'risk-exit': 3, 'data-unavailable': 4, 'stop-near': 5, 'product-profit-gap': 5, 'product-giveback': 5, 'target-extension': 6, 'target': 7,
                'signal-change': 7, 'market-scenario': 7}
    ordered = sorted(events, key=lambda e: min(priority.get(e['data']['eventKind'],8),3.5) if e['data'].get('protectionUrgency') in ('gross-purchase-mark-crossed','material-observed-giveback','material-model-stop-tightening') else priority.get(e['data']['eventKind'],8))
    message = copy.deepcopy(ordered[0])
    urgent = ordered[0]['data']['eventKind'] in ('ko-hit', 'stop-hit', 'reversal', 'risk-exit')
    advisory = {'target', 'target-extension', 'trailing-stop', 'profit-protection', 'profit-weak', 'product-profit-gap', 'product-giveback', 'signal-change', 'market-scenario', 'initial-stop', 'risk-warning', 'risk-confirmed'}
    visible = [e for e in ordered if not urgent or e['data']['eventKind'] not in advisory]
    message['body'] = ' | '.join(e['body'] for e in visible)
    message['data']['events'] = [e['data']['eventKind'] for e in ordered]
    if any(e['data'].get('riskOnly') for e in ordered):
        message['data']['expiresAt'] = min(e['data']['expiresAt'] for e in ordered)
        # A mixed message must retain existing critical warnings after risk opt-out.
        message['data']['riskOnly'] = all(e['data'].get('riskOnly') is True for e in ordered)
    if any(e['data']['kind'] == 'trade' for e in ordered):
        message['data']['kind'] = 'trade'
    return message

