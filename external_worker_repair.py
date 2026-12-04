"""Narrow actuator for the external supervisor. No timer or arbitrary dispatch."""
import hmac
import json
import os

import bob_self_healing
import repair_supervision


def attempt(code):
    import server
    import auxiliary_workers
    if code in auxiliary_workers.CODES:
        if not server.auto_collection.enabled():
            return False
        import investing_card, spot_daily_change, future_comparison
        worker = dict(zip(auxiliary_workers.CODES,
                          (investing_card, spot_daily_change, future_comparison)))[code]
        stopped = worker.health().get('running') is False
        starter = worker.start
    elif code == 'market-worker-stopped':
        state = server.auto_collection.health()
        stopped = state.get('enabled') is True and state.get('running') is False
        starter = server.auto_collection.start
    elif code == 'background-worker-stopped':
        stopped = server.FIB_MONITOR_HEALTH['configured'] and (
            server._FIB_THREAD is None or not server._FIB_THREAD.is_alive())
        starter = server.ensure_fibonacci_monitor
    elif code == 'research-worker-stopped':
        state = server.strategy_lab_background.status()
        stopped = (os.getenv('BOB_SIMULATION_PAUSED') != '1' and server.PUSH_SERVICE_URL
                   and server.PUSH_SERVICE_TOKEN and state.get('enabled') is True
                   and state.get('running') is False)
        def starter():
            server.strategy_lab_background.start(server.fetch_research_hourly_history,
                                                 server.mark_bar_state)
    else:
        return False
    return bob_self_healing.restart_worker(code, stopped, starter, external=True)


def authenticated(handler):
    secret = os.getenv('BOB_WORKER_REPAIR_TOKEN', '')
    supplied = handler.headers.get('Authorization', '').encode()
    return len(secret) >= 32 and hmac.compare_digest(supplied, ('Bearer ' + secret).encode())


def handle(handler):
    if not authenticated(handler):
        handler.send_error(403)
        return
    if repair_supervision.render_analysis_enabled():
        handler.send_error(409)
        return
    code = handler.headers.get('X-Bob-Worker', '')
    if code not in bob_self_healing.WORKERS or handler.headers.get('Content-Length', '0') != '0':
        handler.send_error(400)
        return
    body = json.dumps({'attempted': attempt(code) is True}).encode()
    handler.send_response(200)
    handler.send_header('Content-Type', 'application/json')
    handler.send_header('Cache-Control', 'no-store')
    handler.send_header('Content-Length', str(len(body)))
    handler.end_headers()
    handler.wfile.write(body)
