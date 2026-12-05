"""Capture one actual canonical directional evaluator call for external replay."""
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


def observe(serialized_input, result):
    if (_saved or time.monotonic() < _retry_at or result.get('direction') not in ('LONG', 'SHORT')
            or result.get('ready') is not True or result.get('priceFresh') is not True
            or os.environ.get('BOB_CANDLE_WRITER') == 'external' or not _lock.acquire(False)):
        return
    # The evaluator received this exact immutable string. Do not rebuild the
    # input from a mutable bundle after evaluation or include device settings.
    try:
        if _saved:
            _lock.release()
            return
        threading.Thread(target=_publish, args=(serialized_input, dict(result)),
                         name='candle-signal-receipt', daemon=True).start()
    except Exception:
        _lock.release()
        raise


def _publish(serialized_input, result):
    global _saved, _retry_at
    try:
        evidence = dict(version=1, kind='canonical-directional-candle-replay',
                        revision=os.environ.get('RENDER_GIT_COMMIT'),
                        evaluatorInput=serialized_input, originalResult=result)
        raw = json.dumps(evidence, separators=(',', ':'), allow_nan=False).encode()
        data = gzip.compress(raw, compresslevel=3, mtime=0)
        if len(data) > MAX_PAGE_BYTES:
            raise ValueError('Oversized replay evidence')
        digest = hashlib.sha256(data).hexdigest()
        exchange('pages', digest, data)
        if exchange('pages', digest) != data:
            raise ValueError('R2 replay readback differs')
        _saved = True
        print('BOB_CANDLE_SIGNAL_CAPTURE verified='+digest, flush=True)
    except Exception as exc:
        _retry_at = time.monotonic()+60
        print('BOB_CANDLE_SIGNAL_CAPTURE error='+type(exc).__name__, flush=True)
    finally:
        _lock.release()
