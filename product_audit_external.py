"""Verify committed product proof snapshots through Bob's private status store."""
import base64
import gzip
import hashlib
import json
import logging
import os
import threading
import time
from datetime import datetime

from status_views import rpc

KEY = hashlib.sha256(b'product-audit/committed-original/v1').hexdigest()
LIMIT = 2_000_000
_INTERVAL = 900
_lock = threading.Lock()
_next = 0.0


def transfer(report, feed=None, binding=None, cached_quotes=None):
    source = datetime.fromisoformat(report['lastCheckedAt'].replace('Z', '+00:00'))
    if source.utcoffset() is None or not 0 <= time.time() - source.timestamp() < 115:
        return
    raw = json.dumps(report, ensure_ascii=False, sort_keys=True, separators=(',', ':'), allow_nan=False).encode()
    if len(raw) > LIMIT:
        raise ValueError('audit size')
    compressed = gzip.compress(raw, mtime=0)
    if len(compressed) > 256_000:
        raise ValueError('compressed audit size')
    packet = {'format':'gzip-json-v1', 'sourceAt':report['lastCheckedAt'],
              'sha256':hashlib.sha256(raw).hexdigest(),
              'data':base64.b64encode(compressed).decode('ascii')}
    if feed is not None:
        from classic_product_handoff import encode_list
        try:
            extra = encode_list(feed, report, binding)
            if extra is not None:
                if cached_quotes is not None:
                    from classic_product_handoff import model_terms
                    extra['modelTerms'] = model_terms(feed, cached_quotes(feed['products']), datetime.now().astimezone())
                candidate = dict(packet, classicOriginalList=extra)
                # The separately authenticated checkpoint reader caps its
                # complete SQL response at 500 kB (payload inside JSON).
                if len(json.dumps(json.dumps(candidate)).encode()) < 440000:
                    packet = candidate
        except Exception as exc:
            # Optional enrichment cannot invalidate the original audit export.
            logging.getLogger(__name__).warning('classic-list-export skipped=%s',type(exc).__name__)
    at = source.timestamp()
    if rpc({'op':'save','name':'product-audit','key':KEY,'at':at,'report':packet}) is not True:
        raise ValueError('audit write acknowledgement')
    stored = rpc({'op':'read','views':[{'name':'product-audit','key':KEY,'since':at}]})
    row = stored.get('product-audit') or {}
    # Also catches supersession by another instance and a silently ignored write.
    if row.get('at') != at or row.get('report') != packet:
        raise ValueError('audit readback mismatch')
    restored = gzip.decompress(base64.b64decode(row['report']['data'], validate=True))
    if restored != raw:
        raise ValueError('audit restore mismatch')
    print(f'BOB_AUDIT_EXTERNAL restored=1 raw_bytes={len(raw)} gzip_bytes={len(compressed)} '
          f'source_at={source.isoformat()}', flush=True)


def submit_committed(report, feed=None, binding=None, cached_quotes=None):
    global _next
    if not os.getenv('BOB_SOURCE_D1_TOKEN') or not isinstance(report, dict) or report.get('status') != 'ok':
        return
    with _lock:
        now = time.monotonic()
        if now < _next:
            return
        _next = now + _INTERVAL
    def run():
        try:
            transfer(report, feed, binding, cached_quotes)
        except Exception as exc:
            logging.getLogger(__name__).warning('BOB_AUDIT_EXTERNAL unverified=%s',type(exc).__name__)
    try:
        threading.Thread(target=run, name='product-audit-external', daemon=True).start()
    except RuntimeError:
        logging.getLogger(__name__).warning('BOB_AUDIT_EXTERNAL worker-unavailable')
