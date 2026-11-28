"""Operator-only bounded read-only sample of recent metric originals.

No DDL, archive access, or raw payload output. The supplied
connection must be idle and dedicated to this read-only transaction.
"""
import time
import os
import threading
import copy
from storage_metric_payload_benchmark import benchmark

HOURS = 6
WINDOW_MS = HOURS * 3600 * 1000
PAGE_ROWS = 64
FAMILIES = ('display', 'dmi', 'product', 'trade', 'other')
SQL = """WITH page AS MATERIALIZED (
    SELECT version, scope, bar_at, checked_at, payload
    FROM bob_metric_checks
    WHERE checked_at >= %s AND checked_at < %s
    ORDER BY checked_at DESC LIMIT 64
)
SELECT version, scope, bar_at, checked_at,
       CASE WHEN octet_length(payload::text) <= 8192 THEN payload ELSE NULL END
FROM page"""


def sample(conn, *, now_ms=None):
    """Four nonoverlapping recent six-hour windows; not random or full coverage."""
    now_ms = int(time.time() * 1000) if now_ms is None else now_ms
    if type(now_ms) is not int or now_ms <= 4 * WINDOW_MS:
        raise ValueError('invalid sample clock')
    if not conn.autocommit:
        raise ValueError('dedicated autocommit connection required')
    windows = []
    rows = []
    try:
        with conn.transaction():
            conn.execute('SET TRANSACTION READ ONLY')
            conn.execute("SET LOCAL statement_timeout = '2s'")
            conn.execute("SET LOCAL lock_timeout = '500ms'")
            for i in range(4):
                end = now_ms - i * WINDOW_MS
                start = end - WINDOW_MS
                page = conn.execute(SQL, (start, end)).fetchall()
                if len(page) > PAGE_ROWS:
                    raise ValueError('sample limit exceeded')
                rows.extend(page)
                windows.append({'startMs': start, 'endMsExclusive': end,
                                'rows': len(page), 'atLimit': len(page) == PAGE_ROWS})
        grouped = {k: [] for k in FAMILIES}
        for row in rows:
            family = row[1].split(':', 1)[0] if isinstance(row[1], str) else 'other'
            grouped[family if family in FAMILIES else 'other'].append(row)
        return {'status': 'sampled' if rows else 'empty', 'readOnly': True,
                'scope': 'four-recent-bounded-time-pages-not-representative',
                'windows': windows, 'total': benchmark(rows),
                'families': {k: benchmark(v) for k, v in grouped.items()},
                'physicalBytesFreed': None, 'productionWriterChanged': False}
    except Exception:
        # No partial window result or exception text that could reveal data.
        return {'status': 'unavailable', 'readOnly': True,
                'physicalBytesFreed': None, 'productionWriterChanged': False}


_RUNTIME_LOCK = threading.Lock()
_RUNTIME_CACHE = None
_RUNTIME_NEXT = 0.0


def _runtime_connect():
    import psycopg
    return psycopg.connect(os.environ['DATABASE_URL'], autocommit=True,
        connect_timeout=3, application_name='bob_storage_metric_preview',
        options='-c default_transaction_read_only=on -c statement_timeout=2000 -c lock_timeout=500')


def runtime_preview(*, factory=None, monotonic=None, wall_clock=None):
    """Fixed private diagnostic sample, never a generic SQL endpoint.

    Explicit deployment opt-in, one attempt per six hours (per process),
    no raw rows, and no public DB networking change. Cached timestamps are
    original observation times, not refreshed on reads.
    """
    global _RUNTIME_CACHE, _RUNTIME_NEXT
    if os.getenv('BOB_STORAGE_METRIC_PREVIEW') != '1':
        return {'status': 'disabled', 'readOnly': True}
    if factory is None and not os.getenv('DATABASE_URL'):
        return {'status': 'unconfigured', 'readOnly': True}
    monotonic = monotonic or time.monotonic
    wall_clock = wall_clock or time.time
    if not _RUNTIME_LOCK.acquire(blocking=False):
        return {'status': 'busy', 'readOnly': True}
    try:
        now = monotonic()
        if _RUNTIME_CACHE is not None and now < _RUNTIME_NEXT:
            return copy.deepcopy(_RUNTIME_CACHE)
        # No optional sample during observed OCR/other maintenance activity.
        from ocr_workload_priority import status
        activity = status()
        if activity['maintenancePaused'] or activity['maintenanceRunning']:
            return {'status': 'deferred-workload', 'readOnly': True}
        _RUNTIME_NEXT = now + 6 * 3600
        result = {'status': 'unavailable', 'readOnly': True,
                  'physicalBytesFreed': None, 'productionWriterChanged': False}
        observed = int(wall_clock() * 1000)
        try:
            with (factory or _runtime_connect)() as conn:
                result = sample(conn, now_ms=observed)
        except Exception:
            pass
        result['observedAtMs'] = observed
        _RUNTIME_CACHE = result
        return copy.deepcopy(result)
    finally:
        _RUNTIME_LOCK.release()


_REQUEST_LOCK = threading.Lock()
_REQUEST_RUNNING = False
_REQUEST_NEXT = 0.0


def request_preview():
    """Return cached aggregates immediately; do not hold up storage-health.

    One bounded daemon attempt at a time on the DB-owning process. A
    connection failure is cached by runtime_preview. Requests that see
    busy OCR/maintenance may try again after a minute, not on every poll.
    """
    global _REQUEST_RUNNING, _REQUEST_NEXT
    if os.getenv('BOB_STORAGE_METRIC_PREVIEW') != '1':
        return {'status': 'disabled', 'readOnly': True}
    if not os.getenv('DATABASE_URL'):
        return {'status': 'unconfigured', 'readOnly': True}
    now = time.monotonic()
    if not _REQUEST_LOCK.acquire(blocking=False):
        return {'status': 'busy', 'readOnly': True}
    try:
        if _RUNTIME_CACHE is not None and now < _RUNTIME_NEXT:
            return copy.deepcopy(_RUNTIME_CACHE)
        if _REQUEST_RUNNING or now < _REQUEST_NEXT:
            return {'status': 'busy', 'readOnly': True}
        _REQUEST_RUNNING = True
        _REQUEST_NEXT = now + 60
        def worker():
            global _REQUEST_RUNNING
            try:
                runtime_preview()
            finally:
                with _REQUEST_LOCK:
                    _REQUEST_RUNNING = False
        try:
            threading.Thread(target=worker, name='bob-storage-metric-preview',
                             daemon=True).start()
        except Exception:
            _REQUEST_RUNNING = False
            return {'status': 'unavailable', 'readOnly': True}
        return {'status': 'busy', 'readOnly': True}
    finally:
        _REQUEST_LOCK.release()
