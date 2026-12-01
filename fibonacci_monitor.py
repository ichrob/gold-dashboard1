"""Trade-specific, closed-candle Fibonacci monitoring. No order execution."""
import math
import time

STEPS = {'5m': 300000, '15m': 900000, '1h': 3600000}
LEVELS = {'r382': '38,2 %', 'r500': '50 %', 'r618': '61,8 %', 'r786': '78,6 %', 'e1272': '127,2 %', 'e1618': '161,8 %'}


def number(value):
    if isinstance(value, bool) or not isinstance(value, (float, int)) or not math.isfinite(value) or value <= 0:
        raise ValueError('Ungültiger Monitorwert')
    return float(value)


def validate_monitor(value, now_ms=None):
    if value is None:
        return None
    if not isinstance(value, dict) or value.get('direction') not in ('LONG', 'SHORT') or value.get('timeframe') not in STEPS:
        raise ValueError('Ungültige Fibonacci-Überwachung')
    trade_id = value.get('tradeId')
    if not isinstance(trade_id, str) or not 1 <= len(trade_id) <= 100:
        raise ValueError('Trade-ID fehlt')
    instrument = value.get('instrument')
    if instrument not in ('XAU/USD', 'GC=F'):
        raise ValueError('Historischer Basiswert nicht bestätigt')
    levels = value.get('levels')
    if not isinstance(levels, dict) or set(levels) != set(LEVELS):
        raise ValueError('Fibonacci-Level unvollständig')
    levels = {k: number(levels[k]) for k in LEVELS}
    started = number(value.get('startedAt'))
    now_ms = now_ms or time.time()*1000
    if started > now_ms+5000 or started < 1000000000000:
        raise ValueError('Trade-Start außerhalb des Überwachungsfensters')
    return dict(tradeId=trade_id, direction=value['direction'], timeframe=value['timeframe'], instrument=instrument,
                levels=levels, startedAt=started, processedAt=started, previousClose=number(value.get('previousClose')))


def advance_monitor(monitor, bars, now_ms=None):
    """Return a new checkpoint and alerts; caller persists only after delivery."""
    state = dict(monitor)
    now_ms = now_ms or time.time()*1000
    step = STEPS[state['timeframe']]
    usable = []
    for b in bars or []:
        try:
            opened, close = number(b.get('openTime')), number(b.get('close'))
            if b.get('isOpen') or opened+step > now_ms or b.get('instrument') != state['instrument']:
                continue
            usable.append((opened+step, close))
        except (ValueError, AttributeError):
            continue
    usable = sorted(set(usable))
    if not usable or now_ms-usable[-1][0] > step*2:
        return state, [], 'unavailable'
    alerts = []
    for closed_at, close in usable:
        if closed_at <= state['processedAt']:
            continue
        # Do not retrospectively claim a crossing across a data outage.
        if closed_at-state['processedAt'] > step*2 or now_ms-closed_at > step*2:
            state.update(processedAt=closed_at, previousClose=close)
            continue
        prev = state['previousClose']
        for key, level in state['levels'].items():
            up = prev <= level < close
            down = close < level <= prev
            if not (up or down):
                continue
            favorable = up == (state['direction'] == 'LONG')
            alerts.append(dict(signalId=f"fib:{state['tradeId']}:{int(closed_at)}:{key}:{'up' if up else 'down'}",
                               kind='fibonacci-break', level=key, levelLabel=LEVELS[key], levelPrice=level,
                               price=close, crossed='up' if up else 'down', favorable=favorable,
                               direction=state['direction'], timeframe=state['timeframe'], instrument=state['instrument'], candleClosedAt=closed_at))
        state.update(processedAt=closed_at, previousClose=close)
    return state, alerts, 'active'


def notification_alerts(checkpoint, alerts, now_ms=None):
    """Filter advisory Fib pushes; persist returned cooldown only after delivery."""
    now_ms = time.time()*1000 if now_ms is None else now_ms
    state = dict(checkpoint)
    notified = dict(state.get('notifiedLevels') or {})
    adverse = [event for event in alerts if not event['favorable']]
    if not adverse:
        return state, []
    latest = max(event['candleClosedAt'] for event in adverse)
    selected = []
    for event in adverse:
        if event['candleClosedAt'] != latest:
            continue
        key = event['level']
        last = notified.get(key)
        if last is not None and now_ms-last < 15*60*1000:
            continue
        selected.append(event)
        notified[key] = now_ms
    state['notifiedLevels'] = notified
    return state, selected

def external_results(monitors, token):
    """Send only thresholds and cursors. Subscriptions and trade IDs stay local."""
    import json
    from urllib.request import Request, build_opener
    from bob_auth import NoRedirect

    results = {}
    items = list(monitors.items())
    for offset in range(0, len(items), 32):
        batch = items[offset:offset+32]
        payload = [{k: m[k] for k in ('timeframe', 'levels', 'previousClose', 'processedAt')} for _, m in batch]
        request = Request('https://bob-source-state.robsimon.workers.dev/v1/candle-results/fibonacci',
                          data=json.dumps(payload, allow_nan=False).encode(),
                          headers={'Authorization': 'Bearer '+token, 'Content-Type': 'application/json',
                                   'User-Agent': 'Bob-Fibonacci/1.0'})
        with build_opener(NoRedirect()).open(request, timeout=5) as response:
            raw = response.read(524289)
        if len(raw)>524288:
            raise ValueError('Oversized Fibonacci result')
        reply=json.loads(raw)
        if len(reply['results'])!=len(batch) or abs(time.time()*1000-reply['checkedAt'])>30000:
            raise ValueError('Invalid Fibonacci result')
        for (sid, monitor), result in zip(batch, reply['results']):
            state, alerts, status, last = unpack_result(monitor, result, reply['checkedAt'])
            results[sid] = (state, alerts, status, last)
    return results


def unpack_result(monitor, result, checked_at):
    state = dict(monitor)
    status = result['status']
    processed = number(result['processedAt'])
    if status not in ('active', 'unavailable') or processed < state['processedAt'] or processed > max(checked_at, state['processedAt']):
        raise ValueError('Invalid external checkpoint')
    last = result['lastCloseAt']
    if last is not None and not 0 < number(last) <= checked_at:
        raise ValueError('Invalid external close time')
    state.update(processedAt=processed, previousClose=number(result['previousClose']))
    alerts = []
    for event in result['events']:
        key, up, at = event['level'], event['up'], number(event['closedAt'])
        if type(up) is not bool or not monitor['processedAt'] < at <= processed or status != 'active':
            raise ValueError('Invalid external Fibonacci crossing')
        crossed = 'up' if up else 'down'
        alerts.append(dict(signalId=f"fib:{monitor['tradeId']}:{int(at)}:{key}:{crossed}",
                           kind='fibonacci-break', level=key, levelLabel=LEVELS[key], levelPrice=monitor['levels'][key],
                           price=number(event['close']), crossed=crossed, favorable=up==(monitor['direction']=='LONG'),
                           direction=monitor['direction'], timeframe=monitor['timeframe'], instrument=monitor['instrument'],
                           candleClosedAt=at))
    return state, alerts, status, last
