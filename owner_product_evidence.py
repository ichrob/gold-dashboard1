"""Bounded, anonymous view of already-read, committed product audit evidence.

No reader, database, scheduler or network fallback lives here. The cache keeps
only the versioned metadata projection, never a product, feed or audit report.
Source clocks are immutable; observing an audit grants no trading permission.
"""
from copy import deepcopy
from datetime import datetime
import json
import math
import re
import threading
import time

import degiro_product_audit as audit


MAX_BYTES = 3072
V1_CODES = frozenset((
    'identity', 'list-identity', 'direction', 'underlying', 'currency',
    'factor', 'future', 'venue', 'terminated', 'source-status-conflict',
    'quote', 'quote-time', 'leverage', 'leverage-time', 'ko', 'ko-time',
    'strike', 'ratio', 'maturity', 'market-closed', 'market-status',
))
_RFC3339 = re.compile(
    r'[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}'
    r'(?:\.[0-9]{1,9})?(?:Z|[+-](?:[01][0-9]|2[0-3]):[0-5][0-9])')


def _clock():
    return time.time() * 1000


def _timestamp(value):
    if (not isinstance(value, str) or len(value) > 40 or not value.isascii()
            or not _RFC3339.fullmatch(value)):
        return None
    try:
        return datetime.fromisoformat(value.replace('Z', '+00:00')).timestamp() * 1000
    except (ValueError, OverflowError, OSError):
        return None


def _valid_time(value):
    return value if _timestamp(value) is not None else None


def _limits():
    values = dict(quoteMaxAgeMs=audit.QUOTE_MAX_MS,
                  barrierMaxAgeMs=audit.BARRIER_MAX_MS,
                  reportMaxAgeMs=audit.REPORT_MAX_MS)
    if any(type(v) is not int or not 1 <= v <= 86400000 for v in values.values()):
        raise ValueError('Invalid original product limits')
    return values


def _unavailable(reason, audit_at=None, list_at=None):
    return dict(state='unavailable', reason=reason,
                auditAt=_valid_time(audit_at), listAt=_valid_time(list_at),
                total=None, blocked=None, codes=[])


def context_from_feed(feed, feed_written_at=None):
    """Existing source clocks only. False denotes missing/malformed evidence."""
    if not isinstance(feed, dict) or feed.get('listOrigin') != 'degiro-screenshot':
        return dict(listUploadedAt=None, listCorrectionAt=None, feedWrittenAt=None, feedBinding=None)
    generation = feed.get('listUploadedAt')
    correction = feed.get('listCorrection')
    corrected_at = None if correction is None else (
        _valid_time(correction.get('at')) or False if isinstance(correction, dict) else False)
    if isinstance(feed_written_at, datetime):
        feed_written_at = feed_written_at.isoformat()
    return dict(listUploadedAt=_valid_time(generation) or False,
                listCorrectionAt=(None if corrected_at is None else
                                  _valid_time(corrected_at) or False),
                feedWrittenAt=_valid_time(feed_written_at) or False,
                feedBinding=audit.feed_binding(feed))


def _counts(report):
    items, total = report.get('items'), report.get('total')
    if (type(total) is not int or not 1 <= total <= 12
            or not isinstance(items, list) or len(items) != total):
        raise ValueError('Invalid audit item count')
    counts, blocked = {}, 0
    for item in items:
        if not isinstance(item, dict) or not isinstance(item.get('missing'), list):
            raise ValueError('Missing original audit codes')
        missing = item['missing']
        if len(missing) > len(V1_CODES) or any(
                not isinstance(code, str) or code not in V1_CODES
                or code not in audit.CODES for code in missing):
            raise ValueError('Unknown original audit code')
        codes = set(missing)
        state = item.get('state')
        if state in ('issuer-evidence-complete', 'analysis-evidence-complete'):
            consistent = not codes
        elif state == 'incomplete':
            consistent = bool(codes)
        elif state == 'terminated':
            consistent = 'terminated' in codes
        elif state == 'excluded-factor':
            consistent = 'factor' in codes
        else:
            consistent = False
        if not consistent:
            raise ValueError('Inconsistent original audit state')
        blocked += bool(codes)
        for code in codes:
            counts[code] = counts.get(code, 0) + 1
    return total, blocked, [dict(code=code, count=counts[code]) for code in sorted(counts)]


def _project(report, context, now_ms, *, feed=None):
    report = report if isinstance(report, dict) else {}
    audit_at, list_at = report.get('lastCheckedAt'), report.get('listUploadedAt')
    missing = lambda reason: _unavailable(reason, audit_at, list_at)
    if not report or report.get('status') == 'waiting-for-screenshot':
        return missing('audit-unavailable')
    if not isinstance(context, dict):
        return missing('invalid-evidence')
    generation = context.get('listUploadedAt')
    if generation is None:
        return missing('audit-unavailable')
    if _timestamp(generation) is None:
        return missing('invalid-evidence')
    if report.get('status') == 'checking-new-list' or list_at != generation:
        return missing('generation-mismatch')
    binding, current_binding = context.get('auditFeedBinding'), context.get('feedBinding')
    if binding is None:
        return missing('audit-unavailable')
    if not audit.valid_feed_binding(binding) or not audit.valid_feed_binding(current_binding):
        return missing('invalid-evidence')
    if binding != current_binding:
        return missing('generation-changed')
    source_ms, list_ms = _timestamp(audit_at), _timestamp(list_at)
    if source_ms is None or list_ms is None:
        return missing('invalid-evidence')
    correction = context.get('listCorrectionAt')
    correction_ms = _timestamp(correction) if correction is not None else None
    written_ms = _timestamp(context.get('feedWrittenAt'))
    if (correction is not None and correction_ms is None) or written_ms is None:
        return missing('invalid-evidence')
    if (source_ms > now_ms or list_ms > now_ms
            or written_ms > now_ms
            or (correction_ms is not None and correction_ms > now_ms)):
        return missing('source-future')
    if source_ms < max(list_ms, written_ms, correction_ms or written_ms):
        return missing('generation-changed')
    if now_ms - source_ms > _limits()['reportMaxAgeMs']:
        return missing('source-stale')
    if report.get('status') != 'ok':
        return missing('audit-unavailable')
    # Validate before the existing compatibility view too: unknown/malformed
    # source evidence must not disappear behind a projected terminal/factor row.
    _counts(report)
    if feed is not None:
        report = audit.research_compatibility_view(
            report, now_ms, listed_products=feed.get('products') or [])
    total, blocked, codes = _counts(report)
    return dict(state='observed', reason=None, auditAt=audit_at, listAt=list_at,
                total=total, blocked=blocked, codes=codes)


class EvidenceCache:
    def __init__(self):
        self._lock = threading.Lock()
        self._epoch = self._serial = self._published = 0
        self._minimum_audit_ms = None
        self._observation = _unavailable('not-observed')
        self._source_key = self._clock_rejection = None

    def begin_read(self):
        # Called by the actual DB reader, never by a joining report caller.
        with self._lock:
            self._serial += 1
            return self._epoch, self._serial

    def invalidate(self, now_ms=None):
        # Commit observation is an internal barrier, NEVER a public source time.
        now_ms = _clock() if now_ms is None else now_ms
        if type(now_ms) not in (int, float) or not math.isfinite(now_ms):
            now_ms = math.inf  # An invalid local clock cannot restore availability.
        with self._lock:
            self._epoch += 1
            self._minimum_audit_ms = max(self._minimum_audit_ms or now_ms, now_ms)
            old = self._observation
            self._observation = _unavailable('generation-changed', old['auditAt'], old['listAt'])

    def observe(self, ticket, report, context, now_ms=None, *, feed=None):
        try:
            now_ms = _clock() if now_ms is None else now_ms
            if type(now_ms) not in (int, float) or not math.isfinite(now_ms):
                raise ValueError('Invalid local clock')
            observation = _project(report, context, now_ms, feed=feed)
        except Exception:
            source = report if isinstance(report, dict) else {}
            observation = _unavailable('invalid-evidence', source.get('lastCheckedAt'),
                                       source.get('listUploadedAt'))
        # Projection happens outside this lock; it never encloses DB/network IO.
        with self._lock:
            if (not isinstance(ticket, tuple) or len(ticket) != 2
                    or ticket[0] != self._epoch or ticket[1] < self._published):
                return
            if (observation['state'] == 'observed' and self._minimum_audit_ms is not None
                    and _timestamp(observation['auditAt']) < self._minimum_audit_ms):
                observation = _unavailable('generation-changed', observation['auditAt'],
                                           observation['listAt'])
            binding = context.get('auditFeedBinding') if isinstance(context, dict) else None
            key = (observation['auditAt'], observation['listAt'], binding
                   if audit.valid_feed_binding(binding) else None)
            if self._clock_rejection and self._clock_rejection[0] == key:
                if observation['state'] == 'observed':
                    observation = _unavailable(self._clock_rejection[1], key[0], key[1])
            elif observation['reason'] in ('source-stale', 'source-future'):
                self._clock_rejection = key, observation['reason']
            elif observation['state'] == 'observed':
                self._clock_rejection = None
            self._observation, self._published = observation, ticket[1]
            self._source_key = key

    def snapshot(self, now_ms=None):
        now_ms = _clock() if now_ms is None else now_ms
        limits = _limits()
        with self._lock:
            observation = deepcopy(self._observation)
            reason = None
            if type(now_ms) not in (int, float) or not math.isfinite(now_ms):
                reason = 'invalid-evidence'
            elif observation['state'] == 'observed':
                age = now_ms - _timestamp(observation['auditAt'])
                reason = ('source-future' if age < 0 or _timestamp(observation['listAt']) > now_ms
                          else 'source-stale' if age > limits['reportMaxAgeMs'] else None)
            if reason:
                if observation['state'] == 'observed':
                    # A later wall-clock rollback or re-read of the exact same
                    # source must not revive evidence already found unavailable.
                    self._clock_rejection = self._source_key, reason
                    self._observation = _unavailable(reason, observation['auditAt'], observation['listAt'])
                observation = _unavailable(reason, observation['auditAt'], observation['listAt'])
        value = dict(schemaVersion=1, source='degiro-product-audit', readOnly=True,
                     tradeApproved=False, limits=limits, observation=observation)
        if len(json.dumps(value, ensure_ascii=True, separators=(',', ':')).encode('utf-8')) > MAX_BYTES:
            raise ValueError('Product evidence metadata bound')
        return value


_cache = EvidenceCache()


def begin_read():
    return _cache.begin_read()


def observe_view(ticket, report, context, now_ms=None):
    _cache.observe(ticket, report, context, now_ms)


def observe_loaded(ticket, report, feed, now_ms=None, *, feed_written_at=None, audit_context=None):
    try:
        context = context_from_feed(feed, feed_written_at)
        context['auditFeedBinding'] = (audit_context or {}).get('auditFeedBinding')
    except Exception:
        context = None
    _cache.observe(ticket, report, context, now_ms, feed=feed)


def invalidate():
    _cache.invalidate()


def snapshot(now_ms=None):
    return _cache.snapshot(now_ms)


def attach(result):
    """Optional post-DB metadata cannot turn a successful response into an error."""
    if not isinstance(result, dict):
        return result
    try:
        return dict(result, ownerProductEvidence=snapshot())
    except Exception:
        return result


def attach_ack(payload, result):
    if not isinstance(payload, dict):
        return result
    report = payload.get('report') if isinstance(payload, dict) else None
    if (payload.get('action') != 'report' or not isinstance(report, dict)
            or 'workflowReport' in report or not isinstance(result, dict)
            or result.get('ok') is not True or result.get('saved') is not True
            or not isinstance(report.get('reportId'), str)
            or not re.fullmatch('[0-9a-f]{32}', report['reportId'])
            or result.get('reportId') != report['reportId']):
        return result
    return attach(result)
