"""Anonymous configuration receipts from existing authenticated status reads.

No database, provider request, writer or scheduler belongs here. The bounded
process cache describes a dispatcher configuration, never successful execution.
"""
from datetime import datetime
import json
import math
import re
import threading
import time


MAX_BYTES = 1024
RAW_KEY = '_ownerCloudflareConfig'
KEY = 'ownerCloudflareConfig'
_MISSING = object()
_IDENTITY = dict(schemaVersion=1, source='cloudflare-source-state',
                 scope='dispatcher-configuration', readOnly=True, realOrders=False)
_RAW_KEYS = frozenset((*_IDENTITY, 'observedAt', 'classicDispatchEnabled', 'classicWriterBound'))
_RFC3339 = re.compile(
    r'[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}'
    r'(?:\.[0-9]{1,9})?(?:Z|[+-](?:[01][0-9]|2[0-3]):[0-5][0-9])')


def _clock():
    return time.time() * 1000, time.monotonic() * 1000


def _timestamp(value):
    if (not isinstance(value, str) or len(value) > 40 or not value.isascii()
            or not _RFC3339.fullmatch(value)):
        return None
    try:
        return datetime.fromisoformat(value.replace('Z', '+00:00')).timestamp() * 1000
    except (ValueError, OverflowError, OSError):
        return None


def _limits():
    # The actual existing status lifetime is the single source of this value.
    import status_views
    seconds = status_views.TTL['android-diagnostic-status']
    if type(seconds) is not int or not 1 <= seconds * 1000 <= 86400000:
        raise ValueError('Invalid original status lifetime')
    return dict(reportMaxAgeMs=seconds * 1000)


def _unavailable(reason, observed_at=None):
    return dict(state='unavailable', reason=reason, observedAt=observed_at,
                classicDispatchEnabled=None, classicWriterBound=None)


def _raw(value):
    if not isinstance(value, dict) or len(value) != len(_RAW_KEYS) or set(value) != _RAW_KEYS:
        raise ValueError('Invalid configuration fields')
    if any(type(value[key]) is not type(expected) or value[key] != expected
           for key, expected in _IDENTITY.items()):
        raise ValueError('Invalid configuration identity')
    if (type(value['classicDispatchEnabled']) is not bool
            or type(value['classicWriterBound']) is not bool
            or _timestamp(value['observedAt']) is None):
        raise ValueError('Invalid configuration facts')
    if len(json.dumps(value, separators=(',', ':'), ensure_ascii=True).encode('utf-8')) > MAX_BYTES:
        raise ValueError('Configuration metadata bound')
    return dict(state='observed', reason=None, observedAt=value['observedAt'],
                classicDispatchEnabled=value['classicDispatchEnabled'],
                classicWriterBound=value['classicWriterBound'])


class ConfigurationCache:
    def __init__(self):
        self._lock = threading.Lock()
        self._serial = self._published = 0
        self._observation = _unavailable('not-observed')
        self._last_clock = self._anchor = None
        self._latest_source = self._rejected_source = None
        self._rejected_reason = None

    def begin_read(self):
        # Only the real RPC owner calls this, never a Future joiner.
        with self._lock:
            self._serial += 1
            return self._serial

    def _now(self):
        try:
            clocks = _clock()
            if (not isinstance(clocks, tuple) or len(clocks) != 2
                    or any(type(x) not in (int, float) or not math.isfinite(x) for x in clocks)):
                raise ValueError('Invalid local clock')
        except Exception:
            return None, True
        changed = self._last_clock is not None and any(
            current < previous for current, previous in zip(clocks, self._last_clock))
        self._last_clock = clocks
        return clocks, changed

    def _reject(self, reason, observed_at=None):
        if self._latest_source is not None:
            self._rejected_source = self._latest_source
            self._rejected_reason = reason
        self._observation = _unavailable(reason, observed_at)
        self._anchor = None

    def _age(self, clocks, changed):
        if self._observation['state'] != 'observed':
            return
        original = self._observation['observedAt']
        if changed or clocks is None or self._anchor is None:
            self._reject('clock-changed', original)
            return
        wall, mono = clocks
        source = _timestamp(original)
        receipt_age, receipt_mono = self._anchor
        age = max(wall - source, receipt_age + mono - receipt_mono)
        reason = ('source-future' if wall < source else
                  'source-stale' if age > _limits()['reportMaxAgeMs'] else None)
        if reason:
            self._reject(reason, original)

    def observe(self, ticket, value=_MISSING):
        try:
            observation = _raw(value) if value is not _MISSING else _unavailable('source-unavailable')
        except Exception:
            observation = _unavailable('invalid-evidence')
        with self._lock:
            if type(ticket) is not int or ticket < self._published or not 1 <= ticket <= self._serial:
                return
            self._published = ticket
            clocks, changed = self._now()
            self._age(clocks, changed)
            if observation['state'] != 'observed':
                self._reject(observation['reason'])
                return
            original = observation['observedAt']
            source = _timestamp(original)
            if self._latest_source is not None and source < self._latest_source:
                self._reject('clock-changed', original)
                return
            if self._rejected_source is not None and source <= self._rejected_source:
                # Even a new request cannot redate the same rejected receipt.
                retained = original if self._rejected_reason in (
                    'source-stale', 'source-future', 'clock-changed') else None
                self._observation = _unavailable(self._rejected_reason, retained)
                return
            if source == self._latest_source and self._observation['state'] == 'observed':
                if observation != self._observation:
                    self._reject('invalid-evidence')
                # An identical source receipt keeps its original monotonic anchor.
                return
            self._latest_source = source
            self._observation = observation
            self._anchor = None if clocks is None else (clocks[0] - source, clocks[1])
            self._age(clocks, changed)

    def snapshot(self):
        limits = _limits()
        with self._lock:
            self._age(*self._now())
            observation = dict(self._observation)
        result = dict(_IDENTITY, limits=limits, observation=observation)
        if len(json.dumps(result, separators=(',', ':'), ensure_ascii=True).encode('utf-8')) > MAX_BYTES:
            raise ValueError('Configuration metadata bound')
        return result


_cache = ConfigurationCache()


def begin_read():
    try:
        return _cache.begin_read()
    except Exception:
        return None


def observe_response(ticket, response):
    """Optional extraction never changes the existing RPC result or failure."""
    try:
        value = response.get(RAW_KEY, _MISSING) if isinstance(response, dict) else None
        _cache.observe(ticket, value)
    except Exception:
        pass


def read_failed(ticket):
    observe_response(ticket, {})


def snapshot():
    return _cache.snapshot()


def attach(result):
    if not isinstance(result, dict):
        return result
    # A cached report may carry an older optional field. Never replay that field
    # if the current process lacks a usable receipt or the local helper fails.
    clean = {key: value for key, value in result.items() if key != KEY}
    try:
        return dict(clean, **{KEY: snapshot()})
    except Exception:
        return clean


def attach_status(name, result):
    return attach(result) if name == 'android-diagnostic-status' else result


def attach_ack(payload, result):
    report = payload.get('report') if isinstance(payload, dict) else None
    if (not isinstance(payload, dict) or payload.get('action') != 'report'
            or not isinstance(report, dict) or 'workflowReport' in report
            or not isinstance(result, dict) or result.get('ok') is not True
            or result.get('saved') is not True or not isinstance(report.get('reportId'), str)
            or not re.fullmatch('[0-9a-f]{32}', report['reportId'])
            or result.get('reportId') != report['reportId']):
        return result
    attached = attach(result)
    try:
        if len(json.dumps(attached, ensure_ascii=True, separators=(',', ':')).encode('utf-8')) <= 8192:
            return attached
    except Exception:
        pass
    return {key: value for key, value in result.items() if key != KEY}
