"""Priority admission and in-flight deduplication; never cache completed decisions."""
import copy
import hashlib
import json
import subprocess
import threading
from time import monotonic

MAX_QUEUE_SECONDS = 10
OCR_QUEUE_GRACE_SECONDS = 20
_CONDITION = threading.Condition()
_WAITERS = []
_BUSY = False
_ACTIVE_KIND = None
_FLIGHTS = {}
_STATS = dict(completed=0, failed=0, queueTimeouts=0, shared=0, lastDurationMs=0, lastWaitMs=0)


def status():
    with _CONDITION:
        return dict(_STATS, busy=_BUSY, waiting=len(_WAITERS), inFlight=len(_FLIGHTS), activeKind=_ACTIVE_KIND)


def workload_kind(args):
    # Fixed labels only: never expose command arguments, paths or payloads.
    if '--ocr' in args:
        return 'ocr'
    if args and args[0] == 'node':
        return 'node'
    return 'other'


def _wait_for(predicate):
    """Bound ordinary waits, remembering OCR contention across queue handoffs.

    OCR may finish just before the 10-second deadline while a higher-priority
    Node task takes its place. Looking only at the *current* active kind at
    timeout then mistakenly denies the existing OCR grace to the waiting
    paper-analysis task. Keep a bounded grace if OCR was observed at any
    point during this wait, without increasing the non-OCR limit.
    Caller holds _CONDITION; no additional child process is started here.
    """
    deadline = monotonic() + MAX_QUEUE_SECONDS
    saw_ocr = _ACTIVE_KIND == 'ocr'
    while not predicate():
        remaining = deadline - monotonic()
        if remaining <= 0:
            break
        _CONDITION.wait(remaining)
        saw_ocr = saw_ocr or _ACTIVE_KIND == 'ocr'
    if predicate():
        return True
    if not saw_ocr:
        return False
    return _CONDITION.wait_for(predicate, OCR_QUEUE_GRACE_SECONDS)


def _flight_key(args, options, runner):
    # Market bundles and OCR inputs can already span several MiB. Hash the
    # input separately so waiting callers never create a second full repr.
    options = options.copy()
    data = options.get('input')
    if type(data) in (str, bytes):
        del options['input']
        digest = hashlib.sha256()
        if isinstance(data, bytes):
            digest.update(data)
        else:
            for offset in range(0, len(data), 65536):
                digest.update(data[offset:offset+65536].encode('utf-8', 'surrogatepass'))
        input_key = (type(data).__name__, digest.digest())
    else:
        input_key = None
    metadata = (list(args), sorted(options.items()), runner, input_key)
    return hashlib.sha256(repr(metadata).encode()).digest()


def run(args, priority=1, runner=None, **kwargs):
    global _BUSY, _ACTIVE_KIND
    started = monotonic()
    kind = workload_kind(args)
    blocked_by = None
    # Include the full payload (trade settings, clocks and data) and process options.
    key = _flight_key(args, kwargs, runner)
    with _CONDITION:
        flight = _FLIGHTS.get(key)
        if flight is not None:
            _STATS['shared'] += 1
            if not _wait_for(lambda: flight['done']):
                _STATS['queueTimeouts'] += 1
                raise TimeoutError('Gemeinsame Analyse noch ausgelastet')
            if flight.get('error'): raise flight['error']
            return copy.deepcopy(flight['result'])
        flight = {'done': False}
        _FLIGHTS[key] = flight
        ticket = (priority, started, object())
        _WAITERS.append(ticket)
    acquired = False
    try:
        with _CONDITION:
            if not _wait_for(lambda: not _BUSY and ticket == min(_WAITERS, key=lambda t:t[:2])):
                _STATS['queueTimeouts'] += 1
                blocked_by = _ACTIVE_KIND
                raise TimeoutError('Analyse ausgelastet; nächster Durchlauf erforderlich')
            _WAITERS.remove(ticket)
            _BUSY = acquired = True
            _ACTIVE_KIND = kind
        wait_ms = round((monotonic()-started)*1000)
        command = list(args)
        if command and command[0] == 'node': command.insert(1, '--v8-pool-size=1')
        result = (runner or subprocess.run)(command, **kwargs)
        with _CONDITION:
            flight['result'] = result
            _STATS['failed' if getattr(result, 'returncode', 0) else 'completed'] += 1
        return result
    except BaseException as exc:
        with _CONDITION:
            flight['error'] = exc
            _STATS['failed'] += 1
        raise
    finally:
        with _CONDITION:
            if ticket in _WAITERS: _WAITERS.remove(ticket)
            if acquired:
                _BUSY = False
                _ACTIVE_KIND = None
            flight['done'] = True
            _FLIGHTS.pop(key, None)
            _STATS['lastDurationMs'] = round((monotonic()-started)*1000)
            _STATS['lastWaitMs'] = locals().get('wait_ms', _STATS['lastDurationMs'])
            summary = dict(_STATS, priority=priority, waiting=len(_WAITERS),
                           kind=kind, blockedBy=blocked_by)
            _CONDITION.notify_all()
        print('BOB_EVALUATOR '+json.dumps(summary), flush=True)

