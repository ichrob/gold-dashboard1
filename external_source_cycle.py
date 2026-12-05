"""Source reads and journal observations driven by the external clock."""
import threading
import time

import diagnostic_history
import external_worker_repair
import market_recovery
import repair_supervision

_lock = threading.Lock()
_last_slot = -1
_state = {'clockSamples': 0, 'completed': 0}


def status():
    with _lock:
        state = _state.copy()
    journal = diagnostic_history.status()
    for name in ('lastHealthObservedAt', 'lastHealthAcknowledgedAt'):
        state[name] = journal.get(name)
    return state


def sample(slot, now):
    global _last_slot
    if type(slot) is not int or not 0 <= now - slot < 30 or slot % 30:
        return 400
    with _lock:
        if slot <= _last_slot:
            return 204
        _last_slot = slot
        _state.update(lastClockAt=now, clockSamples=_state['clockSamples'] + 1)
    if repair_supervision.render_analysis_enabled():
        return 204  # Clock rehearsal while the local producer is responsible.
    import server
    market_recovery.tick()
    diagnostic_history.health(server.service_health(record_repair=False))
    with _lock:
        _state.update(lastCompletedAt=time.time(), completed=_state['completed'] + 1)
    return 204


def handle(handler):
    if not external_worker_repair.authenticated(handler):
        handler.send_error(403)
        return
    raw = handler.headers.get('X-Bob-Source-Slot', '')
    if not raw.isascii() or not raw.isdigit() or len(raw) > 12 or handler.headers.get('Content-Length', '0') != '0':
        handler.send_error(400)
        return
    code = sample(int(raw), time.time())
    handler.send_response(code)
    handler.send_header('Cache-Control', 'no-store')
    handler.end_headers()
