"""Bound expensive report reads before acquiring a database connection.

Only overlapping identical reads share work; no completed result is cached.
Callers must authenticate before admission. Writes never enter this gate.
"""
import copy
import threading
import time
from concurrent.futures import Future, TimeoutError as FutureTimeoutError

_lock=threading.Lock()
_pending={}
# The smallest Render database timed out when two distinct authenticated
# reports overlapped a bounded background harvest.  Keep database-backed
# report loaders single-flight; identical callers still share one Future.
_MAX_ACTIVE_LOADS=1
_slots=threading.BoundedSemaphore(_MAX_ACTIVE_LOADS)
_ACTIVE_LOADS=0
_ACTIVE_CLASS=None
_ACTIVE_STARTED=None
_LAST_CAPACITY=None
# Fixed categories only: no report keys, user filters, hashes or payloads.
_REPORT_CLASSES=frozenset(('improvement','diagnostics','simulation-status',
    'comparison-status','research-status','intraday-research','storage-health',
    'product-audit','candidate-proofs','risk-paper','monitor-status',
    'android-diagnostic-status','android-read-status','email-import','list-correction',
    'audit','video-evidence','signal-history','push-delivery-history','other'))
_PARAMETERIZED=frozenset(('audit','video-evidence','signal-history','push-delivery-history'))


def report_class(key):
    if isinstance(key,str):
        if key in _REPORT_CLASSES:
            return key
        prefix=key.partition(':')[0]
        if prefix in _PARAMETERIZED:
            return prefix
    return 'other'
_COUNTERS=dict(completed=0, failed=0, capacityTimeouts=0,
               queueFull=0, joined=0, joiningTimeouts=0)


def status():
    """Small process-local counters only; never disclose report keys/payloads."""
    with _lock:
        last=_LAST_CAPACITY or {}
        return dict(status='observed', readOnly=True, realOrders=False,
                    activeReportClass=_ACTIVE_CLASS,
                    activeReportAgeSeconds=(round(max(0,time.monotonic()-_ACTIVE_STARTED),3)
                        if _ACTIVE_STARTED is not None else None),
                    lastCapacityAt=last.get('at'),
                    lastCapacityWaitingClass=last.get('waiting'),
                    lastCapacityActiveClass=last.get('active'),
                    lastCapacityActiveAgeSeconds=last.get('activeAge'),
                    scope='push-process-read-report-admission-since-start',
                    pendingKeys=len(_pending), activeLoads=_ACTIVE_LOADS,
                    maxActiveLoads=_MAX_ACTIVE_LOADS, maxPendingKeys=32, **_COUNTERS)



def read(key, loader):
    global _ACTIVE_LOADS, _ACTIVE_CLASS, _ACTIVE_STARTED, _LAST_CAPACITY
    with _lock:
        future=_pending.get(key)
        owner=future is None
        if owner:
            if len(_pending)>=32:
                _COUNTERS['queueFull']+=1
                raise TimeoutError('Report queue full')
            future=Future()
            _pending[key]=future
    if not owner:
        with _lock:_COUNTERS['joined']+=1
        try:
            return copy.deepcopy(future.result(timeout=40))
        except FutureTimeoutError:
            # An owner's completed TimeoutError is NOT a follower wait timeout.
            if not future.done():
                with _lock:_COUNTERS['joiningTimeouts']+=1
            raise
    admitted=False
    try:
        admitted=_slots.acquire(timeout=30)
        if not admitted:
            with _lock:
                _COUNTERS['capacityTimeouts']+=1
                _LAST_CAPACITY=dict(at=time.time(),waiting=report_class(key),
                    active=_ACTIVE_CLASS,
                    activeAge=(round(max(0,time.monotonic()-_ACTIVE_STARTED),3)
                        if _ACTIVE_STARTED is not None else None))
            raise TimeoutError('Report capacity unavailable')
        with _lock:
            _ACTIVE_LOADS+=1
            _ACTIVE_CLASS=report_class(key)
            _ACTIVE_STARTED=time.monotonic()
        result=loader()  # Only now may the loader borrow a database connection.
        # Prepare the owner response before publishing success to waiting reads.
        # A copy failure must complete the shared future with that error once.
        response=copy.deepcopy(result)
        future.set_result(result)
        with _lock:_COUNTERS['completed']+=1
        return response
    except BaseException as exc:
        with _lock:_COUNTERS['failed']+=1
        future.set_exception(exc)
        raise
    finally:
        with _lock:
            if admitted:
                _ACTIVE_LOADS-=1
                _ACTIVE_CLASS=None
                _ACTIVE_STARTED=None
                # Publish release and its state atomically; otherwise a newly
                # admitted owner can transiently inherit the old active state.
                _slots.release()
            _pending.pop(key,None)
