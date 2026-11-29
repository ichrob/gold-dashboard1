"""Serve the scheduled private simulation view from Cloudflare with its source time."""
from datetime import datetime, timezone
import json
import os
import threading
import time
from urllib.request import Request, build_opener
from zoneinfo import ZoneInfo

from bob_auth import NoRedirect

ZONE = ZoneInfo('Europe/Zurich')
ENDPOINT = 'https://bob-source-state.robsimon.workers.dev/v1/simulation-status'
LIMIT = 950000


def window_start(now):
    local = datetime.fromtimestamp(now, ZONE)
    if local.hour == 16 and local.minute in (10, 11):
        return local.replace(minute=10, second=0, microsecond=0).timestamp()
    if local.minute == 20:
        return local.replace(second=0, microsecond=0).timestamp()
    return None


def exchange(report=None):
    data = None if report is None else json.dumps(report, allow_nan=False, separators=(',', ':')).encode()
    if data is not None and len(data) > LIMIT:
        raise ValueError('Simulation view too large')
    req = Request(ENDPOINT, data=data, method='GET' if data is None else 'PUT',
                  headers={'Authorization':'Bearer ' + os.environ['BOB_SOURCE_D1_TOKEN'],
                           'User-Agent':'Bob-Simulation-Status/1.0', 'Content-Type':'application/json'})
    with build_opener(NoRedirect()).open(req, timeout=5) as response:
        if data is not None:
            if response.status != 204:
                raise OSError('Simulation view write unconfirmed')
            return
        raw = response.read(LIMIT+1)
        if len(raw) > LIMIT:
            raise ValueError('Simulation view too large')
        return json.loads(raw)


def read(start):
    report = exchange()
    observed = datetime.fromisoformat(report['observedAt']).timestamp()
    now = time.time()
    if not start-60 <= observed <= now or now-observed > 180:
        raise ValueError('Simulation view outside requested window')
    report['statusSource'] = {'provider':'Cloudflare D1', 'observedAt':report['observedAt'],
                              'ageSeconds':round(now-observed), 'snapshot':True}
    return report


def start_publisher(load):
    if not os.environ.get('BOB_SOURCE_D1_TOKEN'):
        return

    def publish():
        completed = None
        while True:
            now = time.time()
            target = window_start(now+60)
            if target is not None and 0 < target-now <= 60 and completed != target:
                try:
                    def before_borrowing():
                        if time.time() >= target:
                            raise TimeoutError('Preparation window expired')
                    report = load(before_borrowing)
                    exchange(report)
                    completed = target
                    print('BOB_SIMULATION_VIEW published=true', flush=True)
                except Exception as exc:
                    print('BOB_SIMULATION_VIEW deferred='+type(exc).__name__, flush=True)
            time.sleep(10)
    threading.Thread(target=publish, name='bob-simulation-view', daemon=True).start()
