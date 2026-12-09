"""Capture a canonical direction and a bounded comparison with external windows."""
import gzip
import hashlib
import json
import os
import threading
import time

from cloudflare_candle_history_r2 import MAX_PAGE_BYTES, exchange

_lock = threading.Lock()
_saved = False
_retry_at = 0.0
_before = None
_shadow_saved = False
_shadow_attempts = 0


def observe(serialized_input, result, collector_observation=None):
    if (time.monotonic() < _retry_at or result.get('direction') not in ('LONG', 'SHORT')
            or result.get('ready') is not True or result.get('priceFresh') is not True
            or os.environ.get('BOB_CANDLE_WRITER') == 'external' or not _lock.acquire(False)):
        return
    # The evaluator received this exact immutable string. Do not rebuild the
    # input from a mutable bundle after evaluation or include device settings.
    try:
        if (_shadow_saved or (_shadow_attempts >= 4 and _before is None)
                or (_before and result.get('analysisRequestedAt', 0) <= _before['readCompletedAt'])):
            _lock.release()
            return
        threading.Thread(target=_publish, args=(serialized_input, dict(result), collector_observation),
                         name='candle-signal-receipt', daemon=True).start()
    except Exception:
        _lock.release()
        raise


def _store(evidence):
    raw = json.dumps(evidence, separators=(',', ':'), allow_nan=False).encode()
    data = gzip.compress(raw, compresslevel=3, mtime=0)
    if len(data) > MAX_PAGE_BYTES:
        raise ValueError('Oversized replay evidence')
    digest = hashlib.sha256(data).hexdigest()
    exchange('pages', digest, data)
    if exchange('pages', digest) != data:
        raise ValueError('R2 replay readback differs')
    return digest


def _publish(serialized_input, result, collector_observation=None):
    global _saved, _retry_at, _before, _shadow_attempts, _shadow_saved
    try:
        evidence = dict(version=1, kind='canonical-directional-candle-replay',
                        revision=os.environ.get('RENDER_GIT_COMMIT'),
                        evaluatorInput=serialized_input, originalResult=result)
        first = not _saved
        if first:
            digest = _store(evidence)
            _saved = True
            print('BOB_CANDLE_SIGNAL_CAPTURE verified='+digest, flush=True)
        from candle_signal_window import collector_windows, decision_windows, observe_heads
        if collector_observation and _shadow_attempts < 4:
            # Each dispatch carries its own pre-decision revisions. A new
            # dispatch can match even when an earlier decision's window moved.
            _shadow_attempts += 1
            _before = None
            token = os.environ['BOB_SOURCE_D1_TOKEN']
            after = observe_heads(token)
            windows = collector_windows(collector_observation, result['analysisRequestedAt'], after, token)
            if windows is None:
                # Reuse this real observation as the lower bound for the next decision.
                _before = after
                return
            evidence['externalD1'] = windows
            evidence['version'] = 3
        elif _before is None:
            _shadow_attempts += 1
            _before = observe_heads(os.environ['BOB_SOURCE_D1_TOKEN'])
            return
        else:
            before, _before = _before, None
            evidence['externalD1'] = decision_windows(
                before, result['analysisRequestedAt'], os.environ['BOB_SOURCE_D1_TOKEN'])
            evidence['version'] = 2
        evidence['kind'] = 'canonical-directional-candle-replay-with-external-windows'
        digest = _store(evidence)
        _shadow_saved = True
        print('BOB_CANDLE_SIGNAL_WINDOW verified='+digest, flush=True)
    except Exception as exc:
        _retry_at = time.monotonic() + (180 if _saved else 60)
        marker = 'BOB_CANDLE_SIGNAL_WINDOW' if _saved else 'BOB_CANDLE_SIGNAL_CAPTURE'
        print(marker + ' error=' + type(exc).__name__, flush=True)
    finally:
        _lock.release()
