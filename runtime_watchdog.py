"""Read Cloudflare's bounded watchdog receipt when serving a status request."""
import copy
import threading
import time
from datetime import datetime, timezone
from urllib.request import urlopen

import bob_issue_watchdog as watchdog
from tools import bob_post_deploy_check as release

INTERVAL = 300
RELEASE_INTERVAL = 1800
RECEIPT = 'https://bob-runtime-observer.robsimon.workers.dev/health'
_lock = threading.Lock()
_refresh = threading.Lock()
_next_read = 0.0
_report = {}


def read_receipt():
    def open_receipt(request, timeout):
        return urlopen(request, timeout=2)
    return watchdog.decode(RECEIPT, opener=open_receipt)['latest']


def observation(packet, now):
    observed = datetime.fromtimestamp(packet['at'] / 1000, timezone.utc)
    if not 0 <= now - observed.timestamp() <= INTERVAL + 120:
        raise ValueError('Receipt outside observation window')
    inputs = packet['inputs']
    codes = watchdog.classify(inputs['scanner'], inputs['background'], inputs['push'],
                              market_open=watchdog.active_session(observed))
    codes = [code for code in codes if code in watchdog.CODES and code not in watchdog.PRODUCT_CODES]
    health = dict(state='degraded' if codes else 'ok', codes=codes, checkedAt=observed.isoformat())
    checked = packet['release']
    checked_at = datetime.fromtimestamp(checked['at'] / 1000, timezone.utc)
    head = checked.get('head')
    valid_head = isinstance(head, str) and release.SHA.fullmatch(head)
    verified = checked.get('state') == 'verified' and valid_head
    deployment = dict(state='verified' if verified else 'unconfirmed',
                      reason='exact-healthy-builds' if verified else 'external-evidence-unconfirmed',
                      commit=head[:12] if valid_head else None, checkedAt=checked_at.isoformat(),
                      source='cloudflare')
    if verified:
        deployment['services'] = {'scanner': 'verified', 'push': 'verified'}
    return health, deployment


def snapshot(now=None):
    global _next_read
    now = time.time() if now is None else now
    if _refresh.acquire(blocking=False):
        try:
            if time.monotonic() >= _next_read:
                _next_read = time.monotonic() + 60
                try:
                    health, deployment = observation(read_receipt(), now)
                except (OSError, ValueError, KeyError, TypeError, OverflowError):
                    pass
                else:
                    with _lock:
                        samples = _report.setdefault('samples', [])
                        if not samples or health['checkedAt'] > samples[-1]['checkedAt']:
                            _report.update(health=health, deployment=deployment)
                            samples.append(health)
                            del samples[:-12]
        finally:
            _refresh.release()
    with _lock:
        result = copy.deepcopy(_report)
    for key, maximum in (('health', INTERVAL + 120), ('deployment', RELEASE_INTERVAL + 120)):
        item = result.setdefault(key, dict(state='not-checked'))
        at = release.utc_time(item.get('checkedAt'))
        item['fresh'] = at is not None and 0 <= now - at.timestamp() <= maximum
        if at and not item['fresh']:
            item['observedState'] = item['state']
            item['state'] = 'stale'
    result.update(running=result['health']['fresh'], scheduler='cloudflare', intervalSeconds=INTERVAL,
                  deploymentIntervalSeconds=RELEASE_INTERVAL, independentOfGitHubSchedule=True,
                  readOnly=True, scope='external observations; on-demand receipt')
    return result
