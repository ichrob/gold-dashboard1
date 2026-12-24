"""Bounded read-only operational observations; never invoke repair or trading."""
import paper_case_review
from datetime import datetime, timezone, timedelta
from pathlib import Path
import math
import time
import re
import threading


def fields(value, keys):
    value = value if isinstance(value, dict) else {}
    out = {}
    for key in keys:
        item = value.get(key)
        if item is None or isinstance(item, bool):
            out[key] = item
        elif isinstance(item, str):
            out[key] = clean_text(item)
        elif type(item) in (int, float) and math.isfinite(item):
            out[key] = item
    return out



def collection_cycle_snapshot(value, now=None):
    """Project only bounded scheduler counters from Bob's in-process collection.

    A worker start gap is not independently verified loss of any market tick.
    Unknown, malformed, future-dated or forged availability stays unavailable.
    """
    unavailable = {'status':'unavailable', 'readOnly':True,
                   'workerMissedCyclesVerified':False,
                   'scope':'process-local-worker-starts-not-market-tick-proof'}
    if (not isinstance(value, dict)
            or value.get('readOnly') is not True
            or value.get('workerMissedCyclesVerified') is not False
            or value.get('scope') != unavailable['scope']):
        return unavailable
    status = value.get('status')
    if status == 'not-observed':
        if type(value.get('observedCycles')) is not int or value['observedCycles'] != 0:
            return unavailable
        return dict(unavailable, status='not-observed', observedCycles=0)
    if status != 'observed':
        return unavailable
    integer = lambda key, lo, hi: (type(value.get(key)) is int
                                   and lo <= value[key] <= hi)
    finite = lambda key, lo, hi: (type(value.get(key)) in (int, float)
                                  and math.isfinite(value[key])
                                  and lo <= value[key] <= hi)
    if (not integer('observedCycles', 1, 20)
            or not integer('comparableStartIntervals', 0, 19)
            or value['comparableStartIntervals'] > value['observedCycles']-1
            or not integer('lastDurationMs', 0, 3600000)
            or not integer('configuredSeconds', 1, 1800)
            or not finite('plannedWaitSeconds', 1, 1800)):
        return unavailable
    gaps = ('maxObservedStartGapSeconds', 'lastObservedStartGapSeconds')
    for name in gaps:
        if value.get(name) is not None and not finite(name, 0, 86400):
            return unavailable
    if ((value['comparableStartIntervals'] == 0)
            != (value.get('maxObservedStartGapSeconds') is None)):
        return unavailable
    clocks = []
    for name in ('lastStartedAt', 'lastCompletedAt'):
        t = value.get(name)
        if not isinstance(t, str) or len(t) > 42:
            return unavailable
        try:
            dt = datetime.fromisoformat(t.replace('Z', '+00:00'))
            if dt.tzinfo is None:
                return unavailable
            clocks.append(dt.astimezone(timezone.utc))
        except (TypeError, ValueError, OverflowError):
            return unavailable
    current = datetime.now(timezone.utc) if now is None else now
    if not isinstance(current, datetime) or current.tzinfo is None:
        return unavailable
    current = current.astimezone(timezone.utc)
    age = (current - clocks[1]).total_seconds()
    if (not 0 <= (clocks[1]-clocks[0]).total_seconds() <= 3600
            or age < -2):
        return unavailable
    age = max(0, age)
    # Three nominal cadences distinguish recent from old process-local
    # observations. 'stale' never asserts that a market tick was missed.
    stale_after = max(90, value['configuredSeconds'] * 3)
    freshness = 'stale' if age > stale_after else 'current'
    return {**unavailable, 'status':'observed' if freshness == 'current' else 'stale',
            'freshness':freshness, 'lastCompletionAgeSeconds':round(age, 3),
            'staleAfterSeconds':stale_after,
            **fields(value, ('observedCycles','comparableStartIntervals',
                             'maxObservedStartGapSeconds','lastStartedAt',
                             'lastCompletedAt','lastDurationMs',
                             'configuredSeconds','plannedWaitSeconds',
                             'lastObservedStartGapSeconds'))}



def evaluator_queue_log_sample(logs, *, window_start, window_end,
                               resource_id, has_more=False):
    """Classify a bounded Render evaluator sample without inferring lost work.

    Cumulative counters belong to ONE runtime instance. Never sum them across
    rolling deployments; process-local zero is not verified system recovery.
    Caller-supplied logs cannot independently prove provider provenance.
    """
    import json
    invalid = {'status':'insufficient-evidence', 'readOnly':True,
               'realOrders':False, 'liveVerified':False,
               'completeTrafficProven':False,
               'queueLossVerified':False}
    def clock(value):
        if not isinstance(value, str) or not 10 <= len(value) <= 42:
            return None
        try:
            t = datetime.fromisoformat(value.replace('Z', '+00:00'))
            return t.astimezone(timezone.utc) if t.tzinfo else None
        except (ValueError, OverflowError):
            return None
    start, end = clock(window_start), clock(window_end)
    if (not isinstance(logs, list) or not start or not end or start >= end
            or not isinstance(resource_id, str) or not resource_id.startswith('srv-')
            or len(resource_id) > 100 or type(has_more) is not bool):
        return invalid
    samples = {}
    ignored = 0
    for row in logs[:100]:
        stamp = clock(row.get('timestamp')) if isinstance(row, dict) else None
        if stamp is None or not start <= stamp <= end:
            ignored += 1
            continue
        labels = row.get('labels')
        if not isinstance(labels, list):
            ignored += 1
            continue
        labelmap = {}
        for label in labels:
            if isinstance(label, dict) and label.get('name') in ('resource','instance','type'):
                labelmap[label['name']] = label.get('value')
        instance = labelmap.get('instance')
        message = row.get('message')
        if (labelmap.get('resource') != resource_id
                or labelmap.get('type') != 'app'
                or not isinstance(instance, str) or not instance.startswith(resource_id+'-')
                or len(instance) > 150
                or not isinstance(message, str)
                or not message.startswith('BOB_EVALUATOR ')
                or len(message) > 1024):
            ignored += 1
            continue
        try:
            data = json.loads(message[len('BOB_EVALUATOR '):])
        except (ValueError, TypeError):
            ignored += 1
            continue
        keys = ('completed','failed','queueTimeouts','shared',
                'waiting','lastWaitMs','lastDurationMs')
        if (not isinstance(data, dict)
                or any(type(data.get(key)) is not int or not 0 <= data[key] <= 1000000000
                       for key in keys)):
            ignored += 1
            continue
        samples.setdefault(instance, []).append((stamp, data))
    ordered = []
    regressions = 0
    for values in samples.values():
        values.sort(key=lambda item:item[0])
        for (_, previous), (_, following) in zip(values, values[1:]):
            if any(following[k] < previous[k]
                   for k in ('completed','failed','queueTimeouts','shared')):
                regressions += 1
        ordered.extend(v for _, v in values)
    if not ordered:
        return {**invalid, 'sampledRecords':min(100,len(logs)),
                'invalidOrIgnoredRecords':ignored,
                'sampleTruncated':len(logs)>100 or has_more}
    return {'status':'classified-sample', 'readOnly':True, 'realOrders':False,
            'liveVerified':False, 'completeTrafficProven':False,
            'queueLossVerified':False,
            'source':'caller-supplied-bounded-Render-app-log-observations',
            'windowStart':start.isoformat(), 'windowEnd':end.isoformat(),
            'sampledRecords':min(100,len(logs)),
            'validEvaluatorRecords':len(ordered),
            'invalidOrIgnoredRecords':ignored,
            'sampleTruncated':len(logs)>100 or has_more,
            'distinctProcessInstances':len(samples),
            'sameInstanceCounterRegressions':regressions,
            'maxObservedWaiting':max(v['waiting'] for v in ordered),
            'maxLastWaitMs':max(v['lastWaitMs'] for v in ordered),
            'observedNonzeroFailureCounter':any(v['failed']>0 for v in ordered),
            'observedNonzeroQueueTimeoutCounter':any(v['queueTimeouts']>0
                                                      for v in ordered),
            'note':'Process counters restart per instance. Samples cannot prove '
                   'unobserved queue items were not lost, full traffic coverage, '
                   'root cause or repaired alerts. No account or message data.'}



def database_contention_log_sample(logs, *, resource_id, window_start,
                                   window_end, has_more=False):
    """Classify caller-supplied, bounded Render *application* error logs.

    QueryCanceled is NOT necessarily a server-side statement timeout;
    LockNotAvailable is NOT proof that one specified migration caused it.
    The tool never reads or writes a database or returns user/SQL/instance data.
    """
    def unavailable():
        return {'status':'insufficient-evidence', 'readOnly':True,
                'realOrders':False, 'providerVerified':False,
                'fullDatabaseAuditVerified':False, 'causeVerified':False,
                'completeTrafficProven':False}
    def utc(value):
        if not isinstance(value,str) or not 10 <= len(value) <= 42:
            return None
        try:
            t=datetime.fromisoformat(value.replace('Z','+00:00'))
            return t.astimezone(timezone.utc) if t.tzinfo else None
        except (ValueError, OverflowError):
            return None
    start,end=utc(window_start),utc(window_end)
    if (not isinstance(logs,list) or type(has_more) is not bool
            or start is None or end is None or start>=end
            or not isinstance(resource_id,str) or not resource_id.startswith('srv-')
            or len(resource_id)>100):
        return unavailable()
    # Only previously observed fixed, non-personal log markers and paths.
    markers=frozenset(('BOB_RANKING','BOB_METRIC_PRODUCT',
                       'BOB_PRECISION_CAPTURE','BOB_METRIC_CAPTURE','BOB_VIDEO_OCR'))
    routes=frozenset(('/diagnostic-history','/youtube-feed/write',
                      '/research-transcript/read','/research-enhancement/read',
                      '/market-validations/write'))
    counts={'QueryCanceled':0,'LockNotAvailable':0}
    source_counts={}
    accepted=0
    ignored=0
    for row in logs[:100]:
        if not isinstance(row,dict):
            ignored+=1
            continue
        stamp=utc(row.get('timestamp'))
        labels=row.get('labels')
        if stamp is None or stamp<start or stamp>end or not isinstance(labels,list):
            ignored+=1
            continue
        meta={}
        for label in labels:
            if isinstance(label,dict) and label.get('name') in ('resource','type','instance'):
                meta[label['name']]=label.get('value')
        instance=meta.get('instance')
        if (meta.get('resource')!=resource_id or meta.get('type')!='app'
                or not isinstance(instance,str) or len(instance)>150
                or not instance.startswith(resource_id+'-')):
            ignored+=1
            continue
        message=row.get('message')
        if not isinstance(message,str) or len(message)>512:
            ignored+=1
            continue
        parts=message.split()
        if len(parts)==3 and parts[0]=='BOB_PUSH' and parts[1]=='database_busy':
            path=parts[2]  # reject; normal marker needs path and error tokens
            ignored+=1
            continue
        if (len(parts)==4 and parts[0]=='BOB_PUSH'
                and parts[1]=='database_busy'
                and parts[2].startswith('path=')
                and parts[3].startswith('error=')):
            raw=parts[2][len('path='):]
            source=raw if raw in routes else 'other-unclassified'
            error=parts[3][len('error='):]
        elif len(parts)==2 and parts[0] in markers and parts[1].startswith('error='):
            source=parts[0]
            error=parts[1][len('error='):]
        else:
            ignored+=1
            continue
        if error not in counts:
            ignored+=1
            continue
        accepted+=1
        counts[error]+=1
        entry=source_counts.setdefault(source,{'QueryCanceled':0,'LockNotAvailable':0})
        entry[error]+=1
    result=unavailable()
    result.update(status='classified-sample' if accepted else 'insufficient-evidence',
                  source='caller-supplied-bounded-Render-application-error-logs',
                  windowStart=start.isoformat(),windowEnd=end.isoformat(),
                  sampledRecords=min(len(logs),100),validDatabaseErrorRecords=accepted,
                  invalidOrIgnoredRecords=ignored,sampleTruncated=(len(logs)>100 or has_more),
                  errorTypes=counts,
                  sources=[{'source':name,**source_counts[name]}
                           for name in sorted(source_counts)],
                  note='Only fixed log markers and static route names are shown. '
                       'One observed SQL error type does not prove root cause, '
                       'which query was canceled, or 30-day audit completion. '
                       'Missing logs do not establish a healthy database.')
    return result


def market_snapshot(live, cached_at, now=None):
    now = time.time() if now is None else now
    live = live if isinstance(live, dict) else {}
    age = now - cached_at if cached_at else None
    bars = (live.get('history') or {}).get('bars_by_tf') or {}
    from market_review import frame_health
    from background_push import degiro_session
    # The user's 08:00–22:00 routine is not an exchange closure signal.
    # Report it as context only; do not turn stale candles into fresh candles.
    session_mode = degiro_session(now * 1000)
    return {'status': 'unavailable' if not live else 'stale' if age is None or not 0 <= age <= 120 else live.get('status', 'observed'),
            'sessionMode': session_mode,
            'cacheAgeSeconds': age, 'cachedAt': cached_at or None,
            'source': fields(live.get('spots'), ('spot_price_as_of', 'primary', 'xaus_is_spot', 'is_genuine_xauusd_spot')),
            'candles': {tf: {'integrity':frame_health(bars.get(tf, []), tf, now*1000), 'count':len(bars.get(tf, [])),
                            'last': fields(bars[tf][-1], ('openTime','source','instrument')) if bars.get(tf) else None}
                        for tf in ('1m','5m','15m','30m','1h','4h')},
            'scope':'cached-input-diagnostics-not-forecast-quality',
            'freshnessNote':'120s cache threshold; compare collection cadence and session mode before diagnosing a stalled job'}


def simulation_runtime_brief(paper):
    """Small, read-only paper heartbeat retained if detailed MCP data is omitted.

    This is a projection of already loaded controls, never another database
    query, live trade verification, quote validation or performance claim.
    """
    missing = {'status':'unavailable', 'readOnly':True, 'realOrders':False,
               'scope':'bounded-stored-paper-heartbeat-not-trade-outcome-proof'}
    if not isinstance(paper, dict) or paper.get('status') not in (
            'observed', 'partial', 'unavailable'):
        return dict(missing, reason='paper-report-unavailable')
    health = paper.get('paper')
    if not isinstance(health, dict):
        return dict(missing, reason='paper-heartbeat-unavailable')
    # An older/minimal paper snapshot has no durable-account counters.
    # Do not add a misleading placeholder to the size-limited report in
    # that case; the existing simulation status remains authoritative.
    total = health.get('accountsTotal')
    checked = health.get('accountsChecked')
    if (type(total) is not int or type(checked) is not int
            or not 0 <= checked <= total <= 100):
        return dict(missing, reason='paper-account-counts-unavailable')
    state = health.get('state')
    if state not in ('ok', 'warming', 'degraded', 'paused'):
        state = 'unavailable'
    accounts = paper.get('accounts')
    accounts = accounts if isinstance(accounts, list) else []
    push = paper.get('push') if isinstance(paper.get('push'), dict) else {}
    admission = paper.get('reportAdmission')
    campaign = paper.get('qualityCampaign')
    projection = {
        **missing,
        'status':('observed' if paper.get('status') == 'observed'
                  and state in ('ok', 'warming', 'paused') else 'partial'),
        'paper':{**fields(health, ('sessionMode','accountsTotal','accountsChecked',
                                  'maxCheckAgeSeconds')), 'state':state},
        'profilesObserved':len(accounts),
        'runningProfiles':sum(a.get('status') == 'running' for a in accounts
                               if isinstance(a, dict)),
        'completedProfiles':sum(a.get('status') == 'completed' for a in accounts
                                 if isinstance(a, dict)),
        'evaluator':fields(push.get('evaluator'), ('completed','failed',
                           'queueTimeouts','waiting','inFlight','lastDurationMs')),
        'reportAdmission':fields(admission, ('activeLoads','capacityTimeouts',
                                  'queueFull','joiningTimeouts')),
        'qualityCampaign':fields(campaign, ('status','state')),
        'sourceStatus':paper.get('status'),
        'freshMarketInputsVerified':False,
        'strategyWinnerConfirmed':False,
        'note':'Durable account checks are not verified signal quality, product '
               'fills, profit or complete historical test coverage.'
    }
    # Preserve the existing response budget. The local-owner pause is not
    # the external ledger status; reuse the note instead of adding duplicate
    # top-level fields to every heartbeat (including degraded heartbeats).
    reason = health.get('pauseReason')
    if state == 'paused' and reason == 'owner-storage-pause':
        projection['paper']['pauseReason'] = reason
        projection['note'] = 'Local PostgreSQL controls only; external campaign not reported.'
    # Optional attribution must not consume the core heartbeat budget when
    # older push builds or a fresh process have no observation yet.
    attribution = fields(admission, ('activeReportClass','activeReportAgeSeconds',
        'lastCapacityAt','lastCapacityWaitingClass','lastCapacityActiveClass',
        'lastCapacityActiveAgeSeconds'))
    projection['reportAdmission'].update({k:v for k,v in attribution.items()
                                         if v is not None})
    return projection


def new_studies_brief(paper, now_ms=None):
    """Retain bounded, independent new-study evidence when history is truncated.

    Project ONLY already-read, sanitized study controls. No new SQL, retries,
    paper writes, inferred trades or success claims from a running worker.
    """
    if not isinstance(paper, dict):
        return None
    # One consistent read-time clock for witness expiry, study health and
    # worker staleness. Omitted now_ms must not bypass stale-evidence filtering.
    now_ms = time.time()*1000 if now_ms is None else now_ms
    keys = ('qualityCampaign', 'shadowStudies', 'intradayTimingStudy', 'rapidLeverageStudy')
    if not any(isinstance(paper.get(k), dict) for k in keys):
        return None
    quality = paper.get('qualityCampaign') or {}
    shadow = paper.get('shadowStudies') or {}
    timing = paper.get('intradayTimingStudy') or {}
    rapid = paper.get('rapidLeverageStudy') or {}
    entry = shadow.get('entryExitComparison') or {}
    modeled = quality.get('modeledSimulation') or {}
    # The last episode's checkedAt can be days old while the study's worker
    # still evaluates live inputs. These are separate original timestamps.
    observation = entry.get('inputObservation') if isinstance(entry,dict) else None
    observation = observation if isinstance(observation,dict) else {}
    input_reason = observation.get('reason')
    allowed_reasons = ('original-input-unverified','waiting-for-direction',
                       'active-episode-limit','direction-already-active',
                       'eligible-episode-input')
    input_quality = observation.get('inputQuality')
    input_quality = input_quality if isinstance(input_quality,dict) else {}
    def value(v, k):
        return fields(v if isinstance(v, dict) else {}, (k,)).get(k)
    def core(v):
        return fields(v if isinstance(v, dict) else {}, ('status', 'checkedAt'))
    study_ids = ('reaction','warning-confirmed','entry-delay','sideways-filter')
    counters = ('id','cycles','original','invalid','estimated','workerErrors',
                'started','complete','inconclusive','open','estimatedComplete')
    def study_counts(control):
        values = control.get('studies') if isinstance(control.get('studies'),list) else []
        return [fields(row,counters) for row in values[:4]
                if isinstance(row,dict) and row.get('id') in study_ids]
    historical = quality.get('historicalReview')
    historical_brief = None
    if isinstance(historical, dict) and historical.get('status') == 'observed':
        counts = historical.get('counts') or {}
        historical_brief = dict(status='observed', cutoffAt=historical.get('cutoffAt'),
            counts={k:counts[k] for k in ('reviewed','modeled','unavailable')
                    if type(counts.get(k)) is int and counts[k] >= 0},
            byStudy={k:v for k,v in (historical.get('byStudy') or {}).items()
                     if k in study_ids and type(v) is int and v >= 0},
            truncated=historical.get('truncated') is True,
            originalEvidenceUnchanged=True, originalResultVerified=False)
    originals = study_counts(quality)
    modeled_rows = study_counts(modeled)
    # Existing simulation report already contains a sanitized reaction record.
    # Project ONLY fixed vocabulary counters, never private source payloads.
    from paper_shadow_studies import ORIGINAL_INPUT_REASONS
    for row in (originals, modeled_rows):
        reaction_row = next((v for v in row if v.get('id') == 'reaction'), None)
        control = quality if row is originals else modeled
        source = next((v for v in (control.get('studies') or [])
                       if isinstance(v,dict) and v.get('id')=='reaction'),None)
        causes = source.get('originalBlockReasons') if isinstance(source,dict) else None
        if reaction_row is not None:
            reaction_row['recentOriginalBlockCode'] = (
                source.get('lastOriginalBlockCode')
                if isinstance(source,dict) and source.get('lastOriginalBlockCode') in ORIGINAL_INPUT_REASONS
                else None)
            reaction_row['originalBlockReasons'] = (
                {code: count for code, count in causes.items()
                 if code in ORIGINAL_INPUT_REASONS
                 and type(count) is int and 0 <= count <= 10**9}
                if isinstance(causes, dict) else {})
            # Only bounded NEW diagnostic witnesses. Historical uncategorized
            # checks cannot be reconstructed or labelled with these clocks.
            recent = source.get('recentOriginalFailureEvidence') if isinstance(source,dict) else None
            witnesses = []
            if isinstance(recent, list):
                for item in recent[-12:]:
                    if not isinstance(item, dict) or item.get('reasonCode') not in ORIGINAL_INPUT_REASONS:
                        continue
                    if item.get('timeframe') not in ('5m','15m'):
                        continue
                    checked_at = item.get('checkedAt')
                    # Read-time truth guard: a stopped worker or a snapshot read
                    # between maintenance cycles must not expose an expired
                    # witness as belonging to the last 20 minutes.
                    if type(now_ms) in (int, float):
                        if (type(checked_at) is not int
                                or not 0 <= now_ms - checked_at <= 20 * 60000):
                            continue
                    witnesses.append(fields(item, ('checkedAt','sourceAt','analysisBarAt',
                        'reasonCode','timeframe','sourceAgeMs','dataSourceDeltaMs',
                        'identityVerified','closedSignalBarMatched','clockRelation')))
            if witnesses:
                reaction_row['recentOriginalFailureEvidence'] = witnesses
            if (isinstance(source, dict)
                    and type(source.get('originalLegacyUnclassified')) is int
                    and source['originalLegacyUnclassified'] >= 0):
                reaction_row['originalLegacyUnclassified'] = source['originalLegacyUnclassified']
        fixed_outcome_reasons = (
            'original-source-gap-over-90s', 'worker-observation-gap-over-90s',
            'delayed-entry-original-unobserved', 'original-path-unverified',
            'terminal-original-exit-unobserved', 'estimated-path-unverified',
        )
        for displayed in row:
            if displayed.get('id') == 'reaction':
                continue
            raw = next((v for v in (control.get('studies') or [])
                        if isinstance(v,dict) and v.get('id')==displayed.get('id')),None)
            reasons = raw.get('inconclusiveEvidenceReasons') if isinstance(raw,dict) else None
            safe_reasons = ({code: count for code, count in reasons.items()
                             if code in fixed_outcome_reasons and type(count) is int
                             and 0 <= count <= 10**9}
                            if isinstance(reasons,dict) else {})
            if safe_reasons:
                displayed['inconclusiveEvidenceReasons'] = safe_reasons
            if (isinstance(raw, dict)
                    and type(raw.get('historicalInconclusiveUnclassified')) is int
                    and raw['historicalInconclusiveUnclassified'] >= 0):
                displayed['historicalInconclusiveUnclassified'] = raw['historicalInconclusiveUnclassified']
    # Read the same prospective original-input evidence as the existing
    # internal watchdog. Historical invalid totals stay in the study counters
    # but must never become a *new* current repair warning by themselves.
    # A missing/old recent window remains unknown, never "healthy".
    paper_health = paper.get('paper') if isinstance(paper.get('paper'),dict) else {}
    raw_reaction = next((s for s in (quality.get('studies') or [])
                         if isinstance(s,dict) and s.get('id')=='reaction'),{})
    from bob_study_health import snapshot as original_study_health, INPUT_CODE
    recent_health = original_study_health({
        'status': quality.get('status'),
        'checkedAt': quality.get('checkedAt'),
        'quality': {
            'recentOriginalChecks': raw_reaction.get('recentOriginalChecks'),
            'recentOriginalOutcomes': raw_reaction.get('recentOriginalOutcomes')
        }
    }, now_ms=now_ms, trading=paper_health.get('sessionMode')=='trading')
    raw_checks = raw_reaction.get('recentOriginalChecks')
    valid_recent = ([s for s in raw_checks if isinstance(s,dict)
                     and type(s.get('at')) is int
                     and type(s.get('valid')) is bool
                     and 0 <= now_ms-s['at'] <= 20*60000]
                    if isinstance(raw_checks,list) and len(raw_checks)<=64 else [])
    recent_input_summary = {
        'status': ('observed' if len(valid_recent)>=12
                   and recent_health.get('status')=='observed'
                   else 'insufficient-recent-evidence'),
        'windowMinutes': 20,
        'sampledChecks': len(valid_recent),
        'invalidChecks': sum(s['valid'] is False for s in valid_recent),
        'currentInputAlert': INPUT_CODE in recent_health.get('codes',[]),
        'readOnly': True, 'originalResultsVerified': False
    }
    # A compact, deterministic quality alert, not an assertion about cause
    # or a proposal to count estimated model outcomes as product fills.
    notices = []
    def warn(code, study, detail):
        if len(notices) < 5:
            notices.append({'code':code,'study':study,'severity':'warning',
                            'detail':detail})
    reaction = next((x for x in originals if x.get('id')=='reaction'),{})
    cycles, invalid = reaction.get('cycles'),reaction.get('invalid')
    if INPUT_CODE in recent_health.get('codes', []):
        warn('STUDY_ORIGINAL_INPUT_GAPS','reaction',
             str(recent_input_summary['invalidChecks'])+'/'+
             str(recent_input_summary['sampledChecks'])+
             ' jüngste Original-Eingangsprüfungen ungültig; Quellenzeiten prüfen')
    for study in ('warning-confirmed','entry-delay','sideways-filter'):
        row = next((x for x in originals if x.get('id')==study),{})
        complete, inconclusive = row.get('complete'),row.get('inconclusive')
        reviewed = (historical_brief.get('byStudy', {}).get(study, 0)
                    if historical_brief else 0)
        # Administrative closure is not a successful original outcome. Keep
        # original counters visible, but don't present fully reviewed history
        # as a current repair alert. Any additional unresolved case still warns.
        if (type(inconclusive) is int and 0 < inconclusive == reviewed
                and historical_brief.get('truncated') is False):
            continue
        if (type(complete) is int and type(inconclusive) is int
                and complete >= 0 and inconclusive >= 0
                and complete + inconclusive >= 10
                and inconclusive * 2 >= complete + inconclusive):
            warn('STUDY_OUTCOMES_INCONCLUSIVE',study,
                 str(inconclusive)+'/'+str(complete+inconclusive)+' abgeschlossene Fälle nicht vergleichbar')
    if (quality.get('status')=='collecting' and
            modeled.get('status') in ('not-started','unavailable','failed')
            and type(cycles) is int and cycles >= 100):
        warn('STUDY_MODEL_FALLBACK_NOT_RUNNING','modeled',
             'Berechnete Studienvariante nicht aktiv')
    # Only trading-window staleness is a worker incident. "Waiting for
    # direction" and intentionally retired shadow studies are never errors.
    health = paper_health
    if health.get('sessionMode') == 'trading' and type(now_ms) in (int,float):
        quality_terminal = (
            quality.get('status') == 'completed-review-required'
            and modeled.get('status') == 'completed-review-required')
        for name, at, terminal in (
                ('quality',quality.get('checkedAt'),quality_terminal),
                ('intraday',timing.get('checkedAt'),
                 timing.get('status') == 'completed-review-required'),
                ('entry-exit',observation.get('checkedAt'),False)):
            if (not terminal and type(at) in (int,float) and math.isfinite(at)
                    and 0 <= now_ms-at and now_ms-at > 180000):
                warn('STUDY_WORKER_OBSERVATION_STALE',name,
                     'Letzte gespeicherte Studienprüfung über 180 Sekunden alt')
    srows = shadow.get('studies') if isinstance(shadow.get('studies'), list) else []
    shadows = []
    for item in srows[:3]:
        if isinstance(item, dict) and item.get('study') in (
                'regime-routing','wait-vs-enter','product-e2e'):
            shadows.append(fields(item, ('study','status','checkedAt','casesStarted',
                'casesPriced','casesInconclusive','openCases')))
    variants = timing.get('variants') if isinstance(timing.get('variants'), list) else None
    arms = entry.get('variants') if isinstance(entry.get('variants'), dict) else None
    return {
        'status':'observed' if (all(isinstance(paper.get(k),dict) for k in keys)
            and all(isinstance(v,dict) and v.get('status') not in
                    (None, 'unavailable','failed','partial')
                    for v in (quality,shadow,timing,entry))) else 'partial',
        'readOnly':True, 'realOrders':False,
        'scope':'new-studies-sanitized-control-sample-not-execution-proof',
        'quality':{**core(quality), 'studies':originals,
                   **({'recentOriginalInput':recent_input_summary}
                      if paper_health.get('sessionMode')=='trading' else {}),
                   'modeled':{**core(modeled), 'studies':modeled_rows},
                   **({'historicalReview': historical_brief} if historical_brief else {})},
        'attention':notices,
        'attentionStatus':'needs-attention' if notices else 'no-current-study-alert',
        'shadow':{'status':value(shadow,'status'),'studies':shadows},
        'entryExit':{**core(entry),
                     'episodesSampled':value(entry,'episodesSampled'),
                     'variantsObserved':len(arms) if arms is not None else None,
                     'workerInputCheckedAt':value(observation,'checkedAt'),
                     'workerInputReason':(input_reason if input_reason in allowed_reasons
                                          else 'unavailable'),
                     'workerInputVerified':(input_quality.get('verified')
                                            if type(input_quality.get('verified')) is bool
                                            else None)},
        'intraday':{**core(timing),
                    'variantsObserved':len(variants) if variants is not None else None,
                    'legacyOpenPositions':value(timing,'legacyOpenPositions')},
        'rapid':rapid_leverage_brief(rapid),
        **({'shortRegime':short_regime_brief(paper['shortRegimeStudy'])}
           if isinstance(paper.get('shortRegimeStudy'),dict) else {}),
        **({'koDistance':ko_distance_brief(paper['koDistanceStudy'])}
           if isinstance(paper.get('koDistanceStudy'),dict) else {}),
        **({'koLeverage':ko_leverage_brief(paper['koLeverageStudy'])}
           if isinstance(paper.get('koLeverageStudy'),dict) else {}),
        **({'entryOpportunities':entry_opportunity_brief(paper['entryOpportunityStudy'])}
           if isinstance(paper.get('entryOpportunityStudy'),dict) else {}),
        'strategyWinnerConfirmed':False,
        'fullOriginalHistoryVerified':False,
    }


def entry_opportunity_brief(control):
    if not isinstance(control,dict):
        return {'status':'unavailable','realOrders':False}
    result=fields(control,('version','status','checkedAt','startedAt','inputStatus',
        'episodes','completedPairs','inconclusivePairs','active','horizonMinutes',
        'assumedRoundTripCostPct','riskBudgetPct','maximumExposurePct','note'))
    from entry_opportunity_study import ARMS
    variants=control.get('variants') or {}
    result['variants']={key:fields(variants[key],('started','closed','skipped','inconclusive',
        'pairedNetR','pairedModelReturnPct','pairedWins','pairedLosses','worstPairedNetR',
        'maxObservedAdverseR','maxObservedFavorableR','additionalEntries','avoidedLosses','missedWins'))
        for key in ARMS if isinstance(variants.get(key),dict)} if isinstance(variants,dict) else {}
    decisions=control.get('lastDecision')
    if isinstance(decisions,dict):
        result['lastDecision']={key:fields(decisions[key],('allowed','reason'))
            for key in ARMS if isinstance(decisions.get(key),dict)}
    result.update(strategyWinnerConfirmed=False,productReturnVerified=False,realOrders=False,liveRulesChanged=False)
    return result


def ko_entry_diagnostics_brief(control):
    """Only prospective, bounded counters; missing evidence is not zero."""
    if not isinstance(control, dict) or type(control.get('version')) is not int or control['version'] != 1:
        return {'status':'not-observed'}
    stages=('analysis-not-ready','price-not-fresh','invalid-spot-or-source-clock',
            'no-confirmed-market-direction','no-verified-stop-target-plan',
            'evaluated-issuer-candidates','no-ranked-candidates',
            'no-verified-issuer-pair','verified-issuer-pair')
    counters=('candidateRows','proofChecks','proofAccepted','eligibleBands')
    def count(v):
        return v if type(v) is int and 0<=v<=1e12 else None
    def clock(v):
        return v if type(v) in (int,float) and math.isfinite(v) and 0<v<=1e15 else None
    stage_counts=control.get('stageCounts')
    last=control.get('last')
    return dict(status='observed',version=1,startedAt=clock(control.get('startedAt')),
        evaluations=count(control.get('evaluations')),
        **{key:count(control.get(key)) for key in counters},
        stageCounts={key:count(stage_counts[key]) for key in stages if key in stage_counts}
            if isinstance(stage_counts,dict) else None,
        last=dict(checkedAt=clock(last.get('checkedAt')),dataAt=clock(last.get('dataAt')),
            stage=last.get('stage') if isinstance(last.get('stage'),str) and last['stage'] in stages else None,
            **{key:count(last.get(key)) for key in counters}) if isinstance(last,dict) else None)


def ko_leverage_brief(control):
    """Sanitized bounded paper-only leverage comparison; never leak ISINs."""
    if not isinstance(control,dict):
        return dict(status='unavailable',realOrders=False)
    allowed={'balanced','high-safe'}
    bands={'buffered-1p5-to-3','medium-3-to-6','wide-6-plus'}
    summary=fields(control,('version','status','checkedAt','policyCount','armCount',
                            'highestModeledLeverage','maxWorstCaseKoStakePct',
                            'stopBudgetPct','maximumHoldingMinutes','opportunities'))
    evidence=control.get('entryDiagnostics')
    summary['entryDiagnostics']={name:ko_entry_diagnostics_brief(
        evidence.get(name) if isinstance(evidence,dict) else None)
        for name in ('balanced','high-safe')}
    rows=control.get('studies')
    summary['studies']=[fields(row,('policy','koTier','started','closed','open',
        'activeLeverage','trailingStopUpdates','unknownIssuerExitBids',
        'unresolvedKO','lastBlock','initialEur','modelCashEur',
        'modelEquityEur','modelRealizedEur','wins','losses','drawdownPct'))
        for row in rows[:6] if isinstance(row,dict)
            and row.get('policy') in allowed and row.get('koTier') in bands] if isinstance(rows,list) else []
    summary.update(readOnly=True,realOrders=False,productReturnVerified=False,
        strategyWinnerConfirmed=False,liveRulesChanged=False)
    return summary


def ko_distance_brief(control):
    """Three evidence-gated issuer-quote cohorts, not broker fills."""
    if not isinstance(control,dict) or control.get('status') not in (
            'collecting','awaiting-first-worker-check'):
        return {'status':'unavailable','readOnly':True,'realOrders':False,
                'productReturnVerified':False}
    allowed={'buffered-1p5-to-3','medium-3-to-6','wide-6-plus'}
    reasons={'waiting-issuer-evidence','original-gold-not-verified',
         'no-confirmed-market-direction','no-verified-stop-target-plan',
         'no-timestamped-issuer-ko-pair','session-closed',
         'same-or-missing-original-signal','stop-risk-unavailable',
         'insufficient-capital','observed-model-entry',
         'daily-loss-limit','cooldown','original-observation-gap',
         'ko-or-product-status-unresolved','dated-exit-bid-not-observed',
         'closed-issuer-bid-model-only'}
    def n(v):
        # Counters and amounts are bounded separately from Unix epoch-ms.
        return v if type(v) in (int,float) and math.isfinite(v) and 0<=v<=1e9 else None
    def epoch_ms(v):
        return v if type(v) in (int,float) and math.isfinite(v) and 0<v<=1e15 else None
    arms=[]
    for a in (control.get('arms') or [])[:3]:
        if not isinstance(a,dict) or a.get('koTier') not in allowed:
            continue
        arms.append(dict(koTier=a['koTier'],
          started=n(a.get('started')),closed=n(a.get('closed')),
          positionOpen=a.get('positionOpen') is True,
          missingExitBid=n(a.get('missingExitBid')),
          unresolvedKo=n(a.get('unresolvedKo')),
          lastBlock=a.get('lastBlock') if a.get('lastBlock') in reasons else None,
          modelCashEur=n(a.get('modelCashEur')),
          modelEquityEur=n(a.get('modelEquityEur')),
          modelRealizedEur=a.get('modelRealizedEur') if
              type(a.get('modelRealizedEur')) in (int,float)
              and math.isfinite(a['modelRealizedEur'])
              and abs(a['modelRealizedEur'])<=1e9 else None))
    checked=control.get('checkedAt')
    return dict(status=control['status'],readOnly=True,realOrders=False,
        checkedAt=epoch_ms(checked),arms=arms,tiersReported=len(arms),
        eligiblePricePairs=n(control.get('eligiblePricePairs')),
        originalQuoteChecks=n(control.get('originalQuoteChecks')),
        originalQuoteChecksMeaning='market-ready-cycles-not-issuer-pair-checks',
        eligiblePricePairsMeaning='virtual-entries-not-all-eligible-candidates',
        entryDiagnostics=ko_entry_diagnostics_brief(control.get('entryDiagnostics')),
        productReturnVerified=False,brokerExecutionVerified=False,
        strategyWinnerConfirmed=False,noHistoricalBackfill=True,
        scope='bounded-eur-issuer-quote-model-without-executable-broker-fills')


def short_regime_brief(control):
    """Compact allowlist: never pass positions, product identities or raw clocks."""
    if not isinstance(control,dict) or control.get('status') not in (
            'collecting','awaiting-first-worker-check'):
        return {'status':'unavailable','readOnly':True,'realOrders':False,
                'productReturnVerified':False}
    families={'trend-reentry','breakout-retest','false-breakout'}
    options={'control','adx20','age25','drift11','rr20','stop10','risk05','closed5m-independent'}
    blockers={'awaiting-source','no-setup','original-minute-coverage',
      'closed-five-minute-coverage','five-minute-signal-not-fresh',
      'atr-unavailable','market-analysis-not-ready','original-spot-not-aligned',
      'session-closed','spot-before-closed-signal','prior-main-signal-age',
      'independent-closed5m-not-fresh','independent-mtf-source-not-fresh',
      'spot-close-drift','original-adx-unavailable','strong-or-opposed-trend',
      'mtf-adx-not-confirmed','ema-20-50-not-confirmed','main-opposes-study',
      'stop-distance-invalid','target-room-insufficient',
      'case-cap-or-cooldown','daily-loss-limit','invalid-stop',
      'study-side-mismatch','awaiting-new-cohort-signal',
      'unobserved-exit-gap'}
    exits={'stop','target','session-exit','time-limit','no-progress','main-opposite'}
    directional={'trend-reentry:closed5m-long':'LONG',
                 'trend-reentry:closed5m-short':'SHORT'}
    matched={'trend-reentry:matched-drift08','trend-reentry:matched-drift11'}
    names={f+':'+opt for f in families for opt in options}|set(directional)|matched
    arms=[]
    for row in (control.get('variants') or [])[:26]:
        if not isinstance(row,dict) or row.get('name') not in names:
            continue
        ls=row.get('leverageScenarios')
        ten=next((e for e in ls if isinstance(e,dict)
            and e.get('leverage')==10),{}) if isinstance(ls,list) else {}
        count=lambda k:row[k] if type(row.get(k)) is int and 0<=row[k]<=1000000 else None
        curr=ten.get('equityEur')
        curr=curr if type(curr) in (int,float) and math.isfinite(curr) and 0<=curr<=1e9 else None
        reasons=row.get('exitCounts')
        started_at=row.get('studyStartedAt')
        started_at=(started_at if type(started_at) in (int,float) and
            math.isfinite(started_at) and started_at>0 else None)
        arms.append(dict(name=row['name'],family=row.get('family') if row.get('family') in families else None,
            studySide=directional.get(row['name']),
            studyStartedAt=started_at if row['name'] in directional or row['name'] in matched else None,
            option=row.get('option') if row.get('option') in options|{'matched-drift08','matched-drift11'} else None,
            started=count('started'),closed=count('closed'),inconclusive=count('inconclusive'),
            open=row.get('open') is True,
            lastBlock=row.get('lastBlock') if row.get('lastBlock') in blockers else None,
            exitCounts={k:v for k,v in reasons.items()
                 if k in exits and type(v) is int and 0<=v<=1000000} if isinstance(reasons,dict) else {},
            modeled10xEquityEur=curr,
            modeled10xReturnPct=round((curr-1000.)/10.,3) if curr is not None else None,
            modeled10xClosed=ten.get('completed') if type(ten.get('completed')) is int else None,
            modeled10xDrawdownPct=ten.get('maxDrawdownPct')
                  if type(ten.get('maxDrawdownPct')) in (int,float)
                  and math.isfinite(ten['maxDrawdownPct']) else None))
    at=control.get('checkedAt')
    return dict(status=control['status'],readOnly=True,realOrders=False,
        checkedAt=at if type(at) in (int,float) and math.isfinite(at) else None,
        configurationsReported=78 if len(arms)==26 else 72 if len(arms)==24 else
        66 if len(arms)==22 else 63 if len(arms)==21 else None,
        variants=arms,productReturnVerified=False,
        strategyWinnerConfirmed=False,modelCostsOnly=True,
        scope='small-original-spot-proxy-brief-no-product-fills')


def rapid_leverage_brief(control):
    """Tiny source-grounded, status-only projection of rapid shadow portfolios.

    Do not manufacture executions or copy full trades, products or private logs.
    """
    if not isinstance(control, dict) or not control:
        return {'status':'unavailable','readOnly':True,'realOrders':False,
                'productReturnVerified':False,'reason':'rapid-study-report-missing'}
    paired_controls = {
        'fast1m-impulse-exit10': 'fast1m-impulse',
        'fast1m-rebound-exit15': 'fast1m-rebound',
        'fast3m-breakout-exit20': 'fast3m-breakout',
        'fast1m-impulse-prev1m': 'fast1m-impulse'}
    permitted = {'breakout','impulse','pullback','news-impulse',
                 'fast1m-impulse','fast1m-rebound','fast3m-breakout',
                 *paired_controls}
    allowed_exits = {'stop-observed','target-observed','reversal-observed',
                     'session-end','time-limit','no-progress',
                     'spot-unavailable','observation-gap'}
    allowed_blockers = {'no-setup','no-verified-scheduled-release',
        'minute-history-gap','minute-evidence-invalid','mixed-minute-sources',
        'five-minute-original-coverage-short','five-minute-original-invalid',
        'five-minute-history-gap','five-minute-signal-not-fresh',
        'original-spot-unavailable','market-session-closed','closed-signal-too-old',
        'spot-before-signal','case-limit-reached','signal-already-used',
        'stop-distance-invalid','closed-original-bars-missing','fresh-closed-5m-missing',
        'original-1m-coverage-missing','fast-quote-chased','fast-daily-loss-limit',
        'fast-cooldown','no-prior-1m-confirmation'}
    result={'status':control.get('status') if control.get('status') in
            ('collecting','awaiting-first-worker-check','completed-review-required')
            else 'unavailable',
            'readOnly':True,'realOrders':False,'productReturnVerified':False,
            'strategyWinnerConfirmed':False}
    for key in ('startedAt','checkedAt'):
        val=control.get(key)
        if type(val) in (int,float) and math.isfinite(val) and val>=0:
            result[key]=val
    source=control.get('lastInput')
    if isinstance(source,dict):
        result['lastInput']={
            'basis':source.get('basis') if source.get('basis') in
                ('closed-original-1m','closed-original-5m') else None,
            'bars':source.get('bars') if type(source.get('bars')) is int and 0<=source['bars']<=120 else None,
            'reason':source.get('reason') if source.get('reason') in allowed_blockers else None,
            'originalSpotFresh':source.get('originalSpotFresh') is True,
            'sourceAt':source.get('sourceAt') if type(source.get('sourceAt')) in (int,float) else None}
    setups=[]
    for a in (control.get('setups') or [])[:11]:
        if not isinstance(a,dict) or a.get('setup') not in permitted:
            continue
        n=lambda key: a[key] if type(a.get(key)) is int and 0<=a[key]<=1000000 else None
        review=a.get('modelReview') if isinstance(a.get('modelReview'),dict) else {}
        row={'setup':a['setup'],'started':n('started'),'closed':n('closed'),
             'inconclusive':n('inconclusive'),'open':a.get('open') is True,
             'latestBlockReason':a.get('latestBlockReason') if
                a.get('latestBlockReason') in allowed_blockers else None,
             'pairedControl':paired_controls.get(a['setup']),
             'entryFilter':('prior-closed-1m-same-direction'
                if a['setup']=='fast1m-impulse-prev1m' else None),
             'modelReview':{
                'status':review.get('status') if review.get('status') in
                    ('exploratory-proxy-only','insufficient-comparable-evidence','unavailable')
                    else 'unavailable',
                'comparableCases':review.get('comparableCases') if
                    type(review.get('comparableCases')) is int else None,
                'exploratoryModelLeader':review.get('exploratoryModelLeader') if
                    review.get('exploratoryModelLeader') in (3,5,8,10,15,20,30)
                    and type(review.get('exploratoryModelLeader')) is int else None,
                'netProductVerified':False,'strategyWinnerConfirmed':False
             }, 'levers':[]}
        if a['setup'] in paired_controls:
            # Only prospective counters for newly registered cohorts. Do not
            # backfill old trades or forward any raw trade/ISIN/trace.
            source_counts=a.get('exitReasonCounts')
            row['exitReasonCounts'] = (
                {k:v for k,v in source_counts.items()
                 if k in allowed_exits and type(v) is int and 0<=v<=1000000}
                if isinstance(source_counts,dict) else {})
            count=a.get('completedObservedRCount')
            mean=a.get('completedMeanObservedR')
            row['completedObservedRCount']=count if type(count) is int and 0<=count<=1000000 else 0
            row['completedMeanObservedR']=(mean if type(mean) in (float,int)
                and math.isfinite(mean) and abs(mean)<=1000 else None)
        # Report every configured lever in the read-only study; the previous
        # four-value subset hid 3x, 8x and 15x from coverage accounting.
        for leverage in (3,5,8,10,15,20,30):
            entry=next((v for v in a.get('levers') or []
                if isinstance(v,dict) and v.get('leverage')==leverage),None)
            if entry:
                modeled=entry.get('modeledReturnPct')
                row['levers'].append({'leverage':leverage,
                    'modeledReturnPct':modeled if type(modeled) in (int,float)
                    and math.isfinite(modeled) and abs(modeled)<=100000 else None,
                    'completed':entry.get('completed') if type(entry.get('completed')) is int else None,
                    'wins':entry.get('wins') if type(entry.get('wins')) is int and 0<=entry['wins']<=1000000 else None,
                    'maxDrawdownPct':entry.get('maxDrawdownPct')
                        if type(entry.get('maxDrawdownPct')) in (int,float)
                        and math.isfinite(entry['maxDrawdownPct'])
                        and 0<=entry['maxDrawdownPct']<=100 else None})
        setups.append(row)
    result['setups']=setups
    result['configurationsReported']=sum(len(a['levers']) for a in setups)
    # A technically running study may still be a losing model. Expose an
    # explicit review flag rather than implying that "no worker alert" means
    # profitable trading. Compare both fixed 5x and 10x paper variants, only
    # after at least 20 paired closed cases; this is NOT a broker P/L finding.
    negative_setups=[]
    for row in setups:
        by_leverage={v['leverage']:v for v in row['levers']}
        a,b=by_leverage.get(5),by_leverage.get(10)
        if (type(row.get('closed')) is int and row['closed']>=20
                and a and b and type(a.get('completed')) is int
                and type(b.get('completed')) is int
                and a['completed']>=20 and b['completed']>=20
                and a.get('modeledReturnPct') is not None
                and b.get('modeledReturnPct') is not None
                and a['modeledReturnPct']<=-10 and b['modeledReturnPct']<=-10):
            negative_setups.append(row['setup'])
    result['modelRiskAssessment']={
        'status':('negative-proxy-review' if negative_setups
                  else 'no-qualifying-negative-pair'),
        'setupsRequiringReview':negative_setups,
        'assessedLeverages':[5,10],
        'minimumCompletedCases':20,'modeledLossThresholdPct':-10,
        'actualProductLossVerified':False,'strategyWinnerConfirmed':False,
        'changesTradeRules':False,
        'scope':'cumulative-cost-assumed-spot-proxy-not-broker-result'}
    result['scope']='original-spot-paper-counterfactual-not-product-profit'
    return result


def collect(readers):
    areas = {}
    for name, reader in readers.items():
        try:
            result = reader()
            areas[name] = result if isinstance(result, dict) else {'status':'unavailable'}
        except Exception:
            # Exception messages can contain URLs, credentials or database values.
            areas[name] = {'status':'unavailable'}
    # Keep a tiny storage status even when the full storage area is later
    # omitted by the private MCP response-size budget. No extra I/O.
    # Status is always sourced from this same already collected snapshot.
    from storage_brief import project as storage_brief
    areas['storageBrief'] = storage_brief(areas.get('storage'))
    # Retain only read-only virtual control balances. The larger paper area may
    # be omitted by the MCP size cap; this separate bounded projection is not
    # a historical trade replay or confirmation of a profitable strategy.
    try:
        from paper_profit_summary import snapshot as profit_snapshot
        paper = areas.get('simulationAndPush')
        accounts = paper.get('accounts') if isinstance(paper, dict) else None
        # No extra diagnostic area for unrelated simulation-only reports.
        # Preserve existing bounded-report size behavior when accounts are absent.
        if isinstance(accounts, list):
            areas['paperProfitEvidence'] = profit_snapshot(accounts)
    except Exception:
        areas['paperProfitEvidence'] = {
            'status': 'unavailable', 'readOnly': True, 'realOrders': False,
            'strategyWinnerConfirmed': False,
            'reason': 'paper-account-control-projection-unavailable'}
    # Keep the actual paper heartbeat even when the heavy simulation area is
    # omitted by the response-size cap; no new IO or changed trading rules.
    brief = simulation_runtime_brief(areas.get('simulationAndPush'))
    if brief.get('status') != 'unavailable':
        areas['simulationRuntimeBrief'] = brief
    # The two isolated experimental accounts have their own compact,
    # read-only control. No new SQL is issued by this projection.
    paper_for_experiments = areas.get('simulationAndPush')
    if isinstance(paper_for_experiments, dict):
        experiment = paper_for_experiments.get('independentIntradayPaper')
        if isinstance(experiment, dict):
            areas['independentIntradayPaper'] = experiment
            brief = risk_study_brief(experiment)
            if brief is not None:
                areas['riskStudyBrief'] = brief
    if isinstance(paper_for_experiments, dict):
        comparison = paper_for_experiments.get('confirmedScenarioShadow')
        if isinstance(comparison, dict):
            areas['confirmedScenarioShadow'] = comparison
    # New studies must remain inspectable even when their detailed 18-arm
    # report exceeds the private response cap.
    studies = new_studies_brief(areas.get('simulationAndPush'))
    if studies is not None:
        areas['newStudiesBrief'] = studies
    # The web process may not run the evaluator itself. Prefer real observations
    # from the push worker when its local capture is unavailable; never recompute.
    worker_analysis = (areas.get('simulationAndPush') or {}).get('analysis')
    runtime_watchdog = (areas.get('simulationAndPush') or {}).get('runtimeWatchdog')
    if isinstance(runtime_watchdog, dict):
        areas['runtimeWatchdog'] = runtime_watchdog
    gap_evidence = (areas.get('simulationAndPush') or {}).get('gapEvidence')
    if isinstance(gap_evidence, dict):
        areas['gapEvidence'] = gap_evidence
        areas['simulationAndPush'] = dict(areas['simulationAndPush'])
        areas['simulationAndPush'].pop('gapEvidence', None)
    entry_blocks = (areas.get('simulationAndPush') or {}).get('entryBlockEvidence')
    if isinstance(entry_blocks, dict):
        # Saved paper-day decisions are independent of the sampled seven-day
        # journal. Keep their bounded, read-only projection separately so an
        # oversized operational history cannot erase the evidence again.
        areas['entryBlockEvidence'] = entry_blocks
        areas['simulationAndPush'] = dict(areas['simulationAndPush'])
        areas['simulationAndPush'].pop('entryBlockEvidence', None)
    # The full multi-stage journal may exceed the response size limit.
    # Preserve only the strictly bounded, already-redacted comparison results
    # as a separate area; never present missing archive data as healthy.
    history = (areas.get('simulationAndPush') or {}).get('history')
    journal = ((history.get('areas') or {}).get('journal')
               if isinstance(history, dict) else None)
    if isinstance(journal, dict):
        before = journal.get('stateComparison')
        deployment = journal.get('deploymentComparison')
        areas['historicalComparisons'] = {
            'status': ('observed' if isinstance(before, dict)
                       and before.get('status') == 'observed-comparison'
                       else 'insufficient'),
            'stateComparison': before if isinstance(before, dict) else
                {'status': 'insufficient-evidence'},
            'deploymentComparison': deployment if isinstance(deployment, dict) else
                {'status': 'insufficient-evidence'},
            'scope': 'bounded-health-journal-comparisons-not-feature-or-trade-proof',
        }
    # Two worker-related goals: compare only previously recorded passive
    # health captures, not trade cycles. Keep this aggregate even when the
    # larger historical journal is omitted by the response-size cap.
    cadence = journal.get('healthCadence') if isinstance(journal, dict) else None
    if isinstance(cadence, dict):
        safe_state = cadence.get('state')
        if safe_state not in ('insufficient-evidence',
                              'outside-trading-window-observation',
                              'sampled-health-capture-timing'):
            safe_state = 'insufficient-evidence'
        safe_status = ('observed' if cadence.get('status') == 'observed'
                       else 'insufficient')
        numeric = ('sampledHealthCaptures', 'sameBuildSessionIntervals',
                   'crossBuildOrSessionBoundariesSkipped',
                   'observedTradingWindowIntervals',
                   'tradingCaptureIntervalsOver90s',
                   'maxTradingCaptureGapSeconds',
                   'observedNonTradingWindowIntervals', 'latestCapturedAt')
        area = {'status':safe_status, 'state':safe_state,
                'readOnly':True, 'realOrders':False,
                'workerMissed30sCyclesVerified':False,
                'workerStoppedVerified':False,
                'scope':'passive-archive-sample-not-worker-heartbeat-proof'}
        area.update({key:value for key in numeric
                     if (value := cadence.get(key)) is not None
                     and type(value) in (int, float) and math.isfinite(value)
                     and value >= 0})
        session = cadence.get('latestSession')
        area['latestSession'] = session if session in (
            'trading','preparation','night','weekend') else 'unknown'
        areas['healthCadence'] = area
    # Carry only the eight safe stage counts across size-limited MCP reports.
    # Never copy the raw journal, timestamps, trace IDs or push payloads.
    if isinstance(journal, dict):
        source = journal.get('stageCoverage')
        keys = ('input', 'analysis', 'analysis-failed', 'push',
                'push-delivery', 'paper-input', 'health', 'transport')
        values = source.get('counts') if isinstance(source, dict) else None
        total = source.get('totalSampled') if isinstance(source, dict) else None
        if (isinstance(values, dict) and set(values) == set(keys)
                and all(type(values[k]) is int and 0 <= values[k] <= 20
                        for k in keys)
                and type(total) is int and total == sum(values.values())
                and source.get('limitPerStage') == 20
                and source.get('status') in ('observed', 'warming')):
            areas['diagnosticStageCoverage'] = {
                'status': source['status'], 'readOnly': True,
                'realOrders': False, 'totalSampled': total,
                'limitPerStage': 20,
                'counts': {k: values[k] for k in keys},
                'handsetDeliveryVerified': False,
                'paperExecutionVerified': False,
                'scope': 'sampled-seven-day-best-effort-history-stage-counts',
            }
        else:
            areas['diagnosticStageCoverage'] = {
                'status':'insufficient', 'readOnly':True, 'realOrders':False,
                'handsetDeliveryVerified':False,
                'paperExecutionVerified':False,
                'scope':'history-stage-counts-missing-or-malformed',
            }
    # Deliberately separate "no archived capture" from failed deliveries or
    # market/paper events. Only the already-sanitized eight-stage aggregate is
    # used; never fetch another database page or join private traces.
    try:
        from diagnostic_capture_handoff import review as review_capture_handoff
        paper_runtime = (areas.get('simulationAndPush') or {}).get('paper')
        areas['diagnosticCaptureHandoff'] = review_capture_handoff(
            areas.get('diagnosticStageCoverage'), paper_runtime)
    except Exception:
        areas['diagnosticCaptureHandoff'] = {
            'status':'insufficient-evidence', 'readOnly':True, 'realOrders':False,
            'originalEventCorrelationVerified':False, 'androidDeliveryVerified':False,
            'virtualExecutionVerified':False, 'continuousCaptureVerified':False,
            'scope':'capture-review-unavailable',
        }
    comparisons = (areas.get('simulationAndPush') or {}).get('comparisonHealth')
    if isinstance(comparisons, dict):
        areas['comparisonHealth'] = comparisons
        areas['simulationAndPush'] = dict(areas['simulationAndPush'])
        areas['simulationAndPush'].pop('comparisonHealth', None)
    stored_research = (areas.get('simulationAndPush') or {}).get('researchReports')
    if isinstance(stored_research, dict):
        # A large simulation/transition area may itself be omitted. Research
        # remains a separate bounded area under the same diagnostic permission.
        areas['strategyReport'] = stored_research
        areas['simulationAndPush'] = dict(areas['simulationAndPush'])
        areas['simulationAndPush'].pop('researchReports', None)
    daily = (areas.get('simulationAndPush') or {}).get('intradayDailyReport')
    if isinstance(daily, dict):
        areas['intradayDailyReport'] = daily
        areas['simulationAndPush'] = dict(areas['simulationAndPush'])
        areas['simulationAndPush'].pop('intradayDailyReport', None)
    if (areas.get('analysis') or {}).get('status') == 'unavailable' and isinstance(worker_analysis, dict) and worker_analysis.get('status') == 'observed':
        areas['analysis'] = {**worker_analysis, 'observationSource':'push-worker'}
    import signal_freshness
    areas['signalFreshness'] = signal_freshness.snapshot(areas)
    return {'readOnly':True, 'realOrders':False,
            'observedAt':datetime.now(timezone.utc).isoformat(),
            'status':'partial' if any(a.get('status') == 'unavailable' for a in areas.values()) else 'observed',
            'schemaVersion':2, 'summary':summary(areas),
            'scope':'operational-observations-not-complete-feature-validation', 'areas':areas}


def recent_paper_outcomes(accounts):
    """Only bounded saved paper-case labels, without financial performance claims."""
    groups=[a.get('recentCases') or {} for a in accounts if isinstance(a,dict)]
    stored=[c for group in groups if group.get('status') == 'observed'
            for c in group.get('items',[]) if isinstance(c,dict)]
    unresolved=[c for c in stored if c.get('status')=='inconclusive']
    def event_present(case, kinds):
        return any(isinstance(e,dict) and e.get('kind') in kinds
                   for e in case.get('events',[])[:20]) if isinstance(case.get('events'),list) else False
    # Causes may overlap, and absent event proof does not imply a normal fill.
    # A model may obtain a later original product quote after its missing-data
    # interval. That is not proof of a correctly timed virtual sale.
    later_priced = sum(c.get('productReturnKnown') is True and
                       event_present(c,{'deferred-sale'}) for c in unresolved)
    pending_price = sum(c.get('productReturnKnown') is False or
                        c.get('productReturnKnown') is None for c in unresolved)
    reasons={
        'recordedGoldDataGap':sum(event_present(c,{'data-gap'}) for c in unresolved),
        'recordedKoOrProductEnd':sum(event_present(c,{'knockout-confirmed',
            'product-terminated','ko-barrier-crossed-observed'}) for c in unresolved),
        'deferredModelSale':sum(event_present(c,{'deferred-sale'}) for c in unresolved),
        'unclassified':sum(not event_present(c,{'data-gap','knockout-confirmed',
            'product-terminated','ko-barrier-crossed-observed','deferred-sale'})
            for c in unresolved)
    }
    return {
        'state':'partial' if any(g.get('status') != 'observed' for g in groups) else 'observed',
        'scope':'last-five-cases-per-paper-account-only-not-full-performance',
        'inconclusiveRecordedCauses':reasons,
        'inconclusivePriceEvidence':{
            'laterModelPricePresentButOriginalExitUnverified':later_priced,
            'originalExitStillUnverified':len(unresolved),
            'noConfirmedLaterModelPrice':pending_price,
            'note':'A fresh issuer price observed later can settle only a virtual model '
                   'at that later clock. It cannot reconstruct the missing original exit, '
                   'DEGIRO execution, net return or win/loss.'},
        'causeScope':'overlap-possible-recorded-events-only-not-ground-truth',
        'observedCases':len(stored),
        'closed':sum(c.get('status') == 'closed' for c in stored),
        'open':sum(c.get('status') == 'open' for c in stored),
        'inconclusive':sum(c.get('status') == 'inconclusive' for c in stored),
        'accountsUnavailable':sum(g.get('status') != 'observed' for g in groups),
        'realOrders':False,'missingResultsAreLosses':False,
        'note':'Unbestätigte Simulationen sind weder realisierte Verluste '
               'noch automatisch behobene Datenlücken.'}


def entry_block_evidence(conn, portfolios, limit=5):
    """Bounded SELECT-only view of saved paper entry decisions.

    The per-day paper records are independent of the sampled seven-day
    diagnostic journal. Product identifiers are deliberately excluded.
    """
    accounts = []
    unavailable = 0
    allowed_directions = {'LONG', 'SHORT', 'NEUTRAL'}
    for profile in portfolios.POLICIES:
        table = portfolios.names(profile)['bob_paper_days']
        try:
            row = conn.execute(
                f'SELECT day,payload FROM {table} ORDER BY day DESC LIMIT 1'
            ).fetchone()
            if not row:
                accounts.append({'profile':profile, 'status':'unavailable',
                    'reason':'no-saved-paper-day'})
                unavailable += 1
                continue
            day, payload = row
            payload = payload if isinstance(payload, dict) else {}
            blocks = payload.get('entryBlocks')
            blocks = blocks if isinstance(blocks, list) else []
            counts = payload.get('entryBlockCounts')
            counts = counts if isinstance(counts, dict) else {}
            safe_counts = []
            total_checks = 0
            for reason, count in counts.items():
                if type(count) not in (int, float) or not math.isfinite(count) or count < 0:
                    continue
                count = int(count)
                total_checks += count
                safe_counts.append({'reason':clean_text(str(reason))[:500],
                                    'checks':count})
            safe_counts.sort(key=lambda item: (-item['checks'], item['reason']))
            # Preserve reason coverage when only the top five labels fit in the
            # bounded read response. Never label the omitted checks "unknown".
            hidden = safe_counts[limit:]
            from paper_simulation import paper_entry_reason_code
            remainder_codes = {}
            for missing in hidden:
                code = paper_entry_reason_code(missing['reason'])
                remainder_codes[code] = remainder_codes.get(code,0)+missing['checks']
            # Compact quarter-hour evidence is deliberately separate from the
            # capped 200-row detail sequence. The first bucket is the real
            # first persisted observation, never a recreated historical window.
            time_windows = []
            raw_windows = payload.get('entryTimeBuckets15mV1')
            if (profile in ('trend800nov', 'normal1000nov', 'ema3000nov', 'noema5000nov', 'early5m1000nov')
                    and isinstance(raw_windows, dict)):
                allowed_codes = {
                    'ema-stretch-and-signal-age', 'ema-stretch', 'signal-age',
                    'gold-stale', 'gold-plan-missing', 'no-direction', 'five-minute-bar-stale', 'candle-history-stale', 'plan-or-timing',
                    'spot-close-distance', 'weak-trend-confirmation',
                    'crv-obstacle', 'ko-safety', 'product-or-quote', 'capital-risk',
                    'entry-checklist', 'duplicate-bar', 'two-candle-wait', 'other'}
                for k, item in sorted(raw_windows.items(),
                                      key=lambda x: str(x[0]), reverse=True)[:16]:
                    if not isinstance(item, dict) or not str(k).isdigit():
                        continue
                    start = int(k)
                    if start <= 0 or start % 900000:
                        continue
                    checks = item.get('checks')
                    if type(checks) is not int or checks < 0:
                        continue
                    directions = item.get('directions')
                    reasons = item.get('reasonCodes')
                    if not isinstance(directions, dict) or not isinstance(reasons, dict):
                        continue
                    safe_dirs = {direction:count for direction,count in directions.items()
                        if direction in allowed_directions and type(count) is int and count >= 0}
                    safe_codes = {code:count for code,count in reasons.items()
                        if code in allowed_codes and type(count) is int and count >= 0}
                    item_out = {'startAt':start,'checks':checks,
                                'directions':safe_dirs,'reasonCodes':safe_codes}
                    for time_key in ('firstAt','lastAt','firstGoldAt','lastGoldAt',
                                     'firstSignalBarAt','lastSignalBarAt'):
                        value = item.get(time_key)
                        if type(value) in (int,float) and math.isfinite(value) and value > 0:
                            item_out[time_key] = value
                    time_windows.append(item_out)
            latest = []
            for record in blocks[-limit:]:
                if not isinstance(record, dict):
                    continue
                item = {
                    'reason':clean_text(str(record.get('reason') or ''))[:500],
                    'direction':(record.get('direction')
                        if record.get('direction') in allowed_directions else 'unknown'),
                    'checks':(int(record.get('checks'))
                        if type(record.get('checks')) in (int, float)
                        and math.isfinite(record.get('checks'))
                        and record.get('checks') >= 0 else None),
                }
                for source, target in (('at', 'at'), ('lastAt', 'lastAt'),
                                       ('goldAt', 'sourceAt'),
                                       ('signalBarAt', 'signalBarAt')):
                    value = record.get(source)
                    if type(value) in (int, float) and math.isfinite(value) and value >= 0:
                        item[target] = value
                for key, maximum in (('signalSource', 80), ('ruleVersion', 100)):
                    value = record.get(key)
                    if isinstance(value, str):
                        item[key] = clean_text(value)[:maximum]
                if isinstance(record.get('plan'), dict):
                    item['plan'] = project(record['plan'],
                        shape('kind', 'entry', 'stop', 'target', 'unit'))
                latest.append(item)
            accounts.append({
                'profile':profile, 'status':'observed', 'day':str(day),
                'totalChecks':total_checks,
                'distinctReasons':len(safe_counts),
                'reasonCounts':safe_counts[:limit],
                'reasonCountsTruncated':len(safe_counts) > limit,
                'otherReasonChecks':sum(row['checks'] for row in hidden),
                'otherReasonCategories':remainder_codes,
                'storedRecords':len(blocks), 'returnedRecords':len(latest),
                'omittedRecords':max(0, len(blocks) - len(latest)),
                'sourceTruncated':payload.get('entryBlocksTruncated') is True,
                'latest':latest,
                'timeWindows15m':time_windows,
                'timeWindowsStored':(len(raw_windows) if isinstance(raw_windows,dict)
                    and profile in ('trend800nov','normal1000nov','ema3000nov','noema5000nov') else 0),
                'timeWindowsReadLimit':16,
                'timeWindowsForwardOnly':True,
                'timeWindowsFirstObservedAt':(payload.get('entryTimeBucketsFirstObservedAt')
                    if type(payload.get('entryTimeBucketsFirstObservedAt')) in (int,float)
                    and math.isfinite(payload['entryTimeBucketsFirstObservedAt']) else None),
                'timeWindowsTruncated':payload.get('entryTimeBucketsTruncated') is True,
            })
        except Exception:
            accounts.append({'profile':profile, 'status':'unavailable',
                             'reason':'entry-block-read-unavailable'})
            unavailable += 1
    observed = len(accounts) - unavailable
    return {
        'status':('observed' if unavailable == 0 else
                  'partial' if observed else 'unavailable'),
        'readOnly':True, 'realOrders':False, 'accounts':accounts,
        'entryBlockRecordLimitPerAccountDay':200,
        'diagnosticJournalRetentionDays':7,
        'paperDayRetention':'separate-per-day-records',
        'scope':'latest-saved-paper-day-per-account-bounded-projection',
        'note':'Counts remain separate from the capped detail sequence. '
               'Quarter-hour buckets are forward-only aggregates, not evidence '
               'of exact signal-by-signal approval. A later record cannot '
               'reconstruct an earlier missing decision.',
    }


def push_snapshot(conn, evaluator, paper_health, portfolios, extended=False):
    """Only SELECT statements; fixed tables and explicit private diagnostic projections."""
    accounts = []
    for profile in portfolios.POLICIES:
        table = portfolios.names(profile)['bob_paper_control']
        row = conn.execute(f'SELECT payload FROM {table} WHERE id=1').fetchone()
        source_control = row[0] if row and isinstance(row[0], dict) else {}
        record = {'profile':profile, **fields(source_control,
            ('enabled','status','checkedAt','startAt','endAt','campaign','signalSource','reason','currency','initialCapital','cash','equity','dayProfit','totalProfit','realizedProfit','costsDebitedEur','costPeriodProfit','costsStartedAt','costsNote'))}
        # The paper ledger already persists the latest trading-window blocker.
        # Keep only enum-validated codes and finite timestamps in this private
        # diagnostic projection; night-session reasons must not overwrite it.
        if profile in ('trend800nov', 'normal1000nov', 'ema3000nov', 'noema5000nov',
                       'trend1000dec', 'normal1000dec', 'early1000dec',
                       'early5m1000nov'):
            from paper_profit_summary import ENTRY_BLOCK_CODES, number
            block_code = source_control.get('lastTradingEntryBlockCode')
            if isinstance(block_code, str) and block_code in ENTRY_BLOCK_CODES:
                record['lastTradingEntryBlockCode'] = block_code
                block_at = number(source_control.get('lastTradingEntryBlockAt'),
                                  timestamp=True)
                if block_at is not None:
                    record['lastTradingEntryBlockAt'] = block_at
        # Existing stored forward controls only: fixed small numbers, no raw
        # trades, provider prices, account credentials or extra database reads.
        from paper_profit_summary import safe_forward_evidence
        record['forwardEvidence'] = safe_forward_evidence(source_control.get('forwardValidation'))
        # The virtual ledger already saves bounded post-exit review counts.
        # No case scan, extra SQL query, raw issuer quote or change to entries.
        if profile in ('ema3000nov','noema5000nov','early1000dec','early5m1000nov'):
            from paper_profit_summary import saved_exit_review
            record['modelExitReview']=saved_exit_review(source_control.get('reflection'))
        accounts.append(record)
    # Single bounded aggregate: distinguish no installed subscription from
    # an existing subscription whose notifications are disabled. No endpoints,
    # tokens, personal portfolio rows, or permission claims leave the server.
    row = conn.execute(
        'SELECT count(*) FILTER (WHERE general_enabled=TRUE OR '
        '(trade_enabled=TRUE AND active_trade=TRUE)), count(*) '
        'FROM subscriptions'
    ).fetchone()
    enabled, registered = row
    result = {'status':'observed', 'paper':paper_health.snapshot(conn), 'accounts':accounts,
            'push': {'activeMonitors':enabled, 'registeredSubscriptions':registered,
                     'subscriptionState':('not-registered' if registered == 0 else
                        'registered-disabled' if enabled == 0 else 'enabled'),
                     'devicePermissionStatus':'not-verified',
                     'deliveryStatus':'not-verified',
                     # Subscription eligibility is not proof of a delivered Android
                     # notification, and no subscriptions is not a push transport failure.
                     'monitorState':('none-enabled' if enabled == 0 else 'subscriptions-observed'),
                     'deliveryNote':('Keine registrierten Push-Subscriptions. '
                         'Geräteberechtigung und tatsächliche Zustellung sind nicht geprüft.'
                         if registered == 0 else
                         'Registrierte Push-Subscriptions vorhanden, aber keine aktiven '
                         'Monitore. Geräteeinstellung und tatsächliche Zustellung sind nicht geprüft.'
                         if enabled == 0 else
                         'Empfangsberechtigte Subscriptions vorhanden; tatsächlicher '
                         'Geräteempfang noch nicht nachgewiesen.'),
                     'evaluator':fields(evaluator.status(), ('completed','failed','queueTimeouts','shared','busy','waiting','inFlight','lastDurationMs','lastWaitMs'))}}
    # Separately observe report-read admission; no SQL, cached report keys or traffic identifiers.
    import report_admission
    result['reportAdmission'] = report_admission.status()
    # Sample the last audit *attempt* without asking the DB for another
    # expensive 30-day query. A fresh Render instance can correctly say unknown.
    import decision_audit
    result['databaseAudit'] = decision_audit.prospective_query_probe()
    if extended:
        result['comparisonHealth'] = __import__('comparison_health').report(conn)
        result['entryBlockEvidence'] = entry_block_evidence(conn, portfolios)
        for account in accounts:
            table = portfolios.names(account['profile'])['bob_paper_cases']
            try:
                with conn.transaction():
                    cases = conn.execute(f'SELECT payload FROM {table} ORDER BY started_at DESC LIMIT 5').fetchall()
                account['recentCases'] = {'status':'observed','items':[project(paper_case_review.project_case(row[0], account['profile']), CASE) for row in cases]}
                # Inspect the SAME five already loaded cases; never run a
                # second historical query or publish their original payloads.
                account['netEvidenceSample'] = __import__('paper_net_evidence').sample([
                    row[0] for row in cases])
            except Exception:
                account['recentCases'] = {'status':'unavailable'}
                account['netEvidenceSample'] = {'status':'unavailable', 'readOnly':True,
                    'realOrders':False, 'brokerNetVerified':False,
                    'reason':'recent-paper-cases-unavailable'}
        # Evidence-only recent-case tally. Never turn unknown/deferred results
        # into closed profits, losses, filled orders or proven source recovery.
        result['recentPaperOutcomes'] = recent_paper_outcomes(accounts)
        # Indexed, SELECT-only probe of nearby *original Gold-API* timestamps.
        # A proximity match is not sufficient evidence to settle any paper trade.
        try:
            result['spotGapArchive'] = __import__('paper_gap_archive').report(conn,accounts)
        except Exception:
            result['spotGapArchive'] = {'status':'unavailable','readOnly':True,
                'reason':'archive-inspection-unavailable'}
        try:
            result['analysisGapArchive'] = __import__('paper_gap_analysis_archive').report(conn,accounts)
        except Exception:
            result['analysisGapArchive'] = {'status':'unavailable','readOnly':True,
                'reason':'analysis-history-inspection-unavailable'}
        # Separate observations of market data actually handed to virtual
        # account evaluators. Historical gaps before this capture stay unknown.
        try:
            result['paperInputArchive'] = __import__('paper_input_evidence').report(conn,accounts)
        except Exception:
            result['paperInputArchive'] = {'status':'unavailable','readOnly':True,
                'reason':'paper-input-history-unavailable'}
        try:
            result['paperInputLatest'] = __import__('paper_input_evidence').latest(conn)
        except Exception:
            result['paperInputLatest'] = {'status':'unavailable','readOnly':True,
                'reason':'paper-input-latest-unavailable'}
        result['history'] = collect({'journal':lambda:__import__('diagnostic_history').report(conn)})
        result['details'] = stored_details(conn)
        # Keep the research report independently addressable when oversized
        # operational history/details are omitted by the response budget.
        result['researchReports'] = result['details']['areas'].get('learning', {'status':'unavailable'})
        result['intradayDailyReport'] = result['details']['areas'].get('intradayDaily', {'status':'unavailable'})
        result['gapEvidence'] = result['details']['areas'].get('gapModels', {}).get('evidenceSummary', {'status':'unavailable'})
        result['analysis'] = analysis_snapshot()
        try:
            with conn.transaction():
                history = __import__('signal_history').report(conn)
                if len(history['records']) > 20:
                    history['records'] = history['records'][:20]
                    history['nextOffset'] = 20
                result['signalHistory'] = history
        except Exception:
            result['signalHistory'] = {'status':'unavailable','readOnly':True}
    return result


def risk_paper_snapshot(value, now=None):
    """Bounded stored 2,000 EUR study state; a heartbeat never proves a fill."""
    base = {'status':'unavailable', 'readOnly':True, 'realOrders':False,
            'scope':'stored-risk-paper-state-not-broker-execution',
            'continuousExecutionVerified':False}
    if not isinstance(value, dict):
        return base
    if value.get('status') == 'not-started':
        return dict(base, reason='risk-paper-not-started')
    if value.get('version') != 'risk-paper-2000-v1' or value.get('realOrders') is not False:
        return dict(base, reason='risk-paper-state-invalid')
    now = time.time()*1000 if now is None else now
    retired_at = value.get('retiredAt')
    retired = (value.get('status') == 'retired'
               and type(retired_at) in (int, float)
               and math.isfinite(retired_at) and 0 < retired_at <= now)
    at = value.get('checkedAt')
    valid_clock = (type(at) in (int, float) and math.isfinite(at)
                   and 0 < at <= now)
    age = (now-at)/1000 if valid_clock else None
    raw = value.get('accounts')
    if not isinstance(raw, dict):
        return dict(base, reason='risk-paper-accounts-missing')
    accounts = []
    for key in ('0', '30', '60'):
        item = raw.get(key)
        if not isinstance(item, dict) or item.get('delaySeconds') != int(key):
            accounts.append({'delaySeconds':int(key), 'status':'unavailable'})
            continue
        accounts.append({
            'status':'observed',
            **fields(item, ('delaySeconds','reason','cash','equity','realized',
                            'closed','wins','incomplete','maxDrawdown','reviewReady',
                            'lastDataAt')),
            'positionOpen':isinstance(item.get('position'), dict),
            'entryPending':isinstance(item.get('pending'), dict),
        })
    complete = all(a['status'] == 'observed' for a in accounts)
    return {**base,
            'status':('retired' if retired else 'unavailable' if not valid_clock
                      else 'stale' if age > 120 else 'observed' if complete else 'partial'),
            **fields(value, ('version','startedAt','checkedAt','retiredAt',
                             'costAssumptionPerSide','entryPolicyStartedAt','dataPolicy')),
            # Fixed public rule identifiers only; never pass arbitrary strings
            # around the generic credential scrubber ("risk-" contains "sk-").
            'entryPolicy':next((p for p in ('risk-early-intraday-v2','risk-confirmed-v1')
                                if value.get('entryPolicy') == p), None),
            'signal':fields(value.get('signal'), ('ready','direction','stage','reason','at','barAt',
                'dataMode','source','sourceAt','computedAt','estimateMethod','anchorBarAt','estimated')),
            'ageSeconds':age, 'staleAfterSeconds':120, 'accounts':accounts,
            'reason':('quality-campaign-legacy-study-retired' if retired else
                      None if valid_clock else 'risk-paper-heartbeat-unconfirmed'),
            'note':'Stored virtual accounts with assumed costs. A fresh check does not '
                   'prove an entry, continuous monitoring or verified returns.'}


def simulation_status(conn, evaluator, paper_health, portfolios):
    """Fast live controls and today's indexed case sample; no history scans."""
    from zoneinfo import ZoneInfo
    result = push_snapshot(conn, evaluator, paper_health, portfolios, extended=False)
    result['observedAt'] = datetime.now(timezone.utc).isoformat()
    result['analysis'] = analysis_snapshot()
    result['scope'] = 'live-controls-and-current-day-case-sample'
    result['historicalEvidence'] = {'status':'not-requested',
        'reason':'extended-history-is-separate-from-live-simulation-status'}
    day = datetime.now(ZoneInfo('Europe/Zurich')).date().isoformat()
    for account in result['accounts']:
        table = portfolios.names(account['profile'])['bob_paper_cases']
        try:
            with conn.transaction():
                conn.execute("SET LOCAL statement_timeout='500ms'")
                # Uses the existing (day, started_at) index on each portfolio.
                rows = conn.execute(f'SELECT payload FROM {table} WHERE day=%s ORDER BY started_at DESC LIMIT 5', (day,)).fetchall()
                conn.execute("SET LOCAL statement_timeout='3s'")
            account['recentCases'] = {'status':'observed', 'day':day,
                'scope':'current-day-latest-five-not-complete-history',
                'items':[project(paper_case_review.project_case(row[0], account['profile']), CASE) for row in rows]}
            # The routine /simulation-status already selected these five daily
            # rows. Reuse their ORIGINAL raw case payloads for the bounded
            # model-net proof, without another SELECT or copying event logs.
            account['netEvidenceSample'] = __import__('paper_net_evidence').sample(
                [row[0] for row in rows])
        except Exception:
            account['recentCases'] = {'status':'unavailable', 'day':day,
                'reason':'current-day-case-read-unavailable'}
            account['netEvidenceSample'] = {'status':'unavailable',
                'readOnly':True, 'realOrders':False, 'brokerNetVerified':False,
                'fullHistoryRead':False, 'reason':'current-day-case-read-unavailable'}
    result['recentPaperOutcomes'] = recent_paper_outcomes(result['accounts'])
    try:
        with conn.transaction():
            conn.execute("SET LOCAL statement_timeout='500ms'")
            result['modelPaperTrials'] = __import__('model_paper_trial').report(conn)
            conn.execute("SET LOCAL statement_timeout='3s'")
    except Exception:
        result['modelPaperTrials'] = {'status':'unavailable','readOnly':True,
            'realOrders':False,'reason':'model-paper-trial-report-unavailable'}
    try:
        with conn.transaction():
            conn.execute("SET LOCAL statement_timeout='600ms'")
            result['modelPlanAudit'] = __import__('handset_planning').model_plan_audit(conn)
            conn.execute("SET LOCAL statement_timeout='3s'")
    except Exception:
        result['modelPlanAudit'] = {'status':'unavailable','readOnly':True,
            'realOrders':False,'reason':'model-plan-audit-read-unavailable'}
    try:
        with conn.transaction():
            result['qualityCampaign'] = __import__('research_restart').report(conn)
    except Exception:
        result['qualityCampaign'] = {'status':'unavailable','realOrders':False}
    try:
        with conn.transaction():
            conn.execute("SET LOCAL statement_timeout='700ms'")
            result['shadowStudies'] = __import__('paper_shadow_studies').report(conn)
            conn.execute("SET LOCAL statement_timeout='3s'")
    except Exception:
        result['shadowStudies'] = {'status':'unavailable','readOnly':True,
                                   'reason':'shadow-study-report-unavailable'}
    try:
        with conn.transaction():
            conn.execute("SET LOCAL statement_timeout='700ms'")
            comparison = __import__('paper_entry_exit_comparison').report(conn)
            conn.execute("SET LOCAL statement_timeout='3s'")
    except Exception:
        comparison = {'status':'unavailable','reason':'entry-exit-report-unavailable'}
    try:
        with conn.transaction():
            conn.execute("SET LOCAL statement_timeout='700ms'")
            comparison['evaluation'] = __import__('paper_comparison_report').report(conn)
            conn.execute("SET LOCAL statement_timeout='3s'")
    except Exception:
        comparison['evaluation'] = {'version':1, 'status':'unavailable',
            'reason':'comparison-evaluation-unavailable', 'strategyWinnerConfirmed':False}
    try:
        with conn.transaction():
            conn.execute("SET LOCAL statement_timeout='700ms'")
            result['intradayTimingStudy'] = __import__('intraday_timing_study').report(conn)
            conn.execute("SET LOCAL statement_timeout='3s'")
    except Exception:
        result['intradayTimingStudy'] = {'status':'unavailable','realOrders':False}
    try:
        with conn.transaction():
            conn.execute("SET LOCAL statement_timeout='700ms'")
            result['rapidLeverageStudy'] = __import__('rapid_leverage_study').report(conn)
            conn.execute("SET LOCAL statement_timeout='3s'")
    except Exception:
        result['rapidLeverageStudy'] = {
            'status':'unavailable','realOrders':False,
            'productReturnVerified':False,'strategyWinnerConfirmed':False}
    try:
        with conn.transaction():
            conn.execute("SET LOCAL statement_timeout='500ms'")
            result['independentIntradayPaper'] = (
                __import__('independent_intraday_paper').report(conn))
            conn.execute("SET LOCAL statement_timeout='3s'")
    except Exception:
        result['independentIntradayPaper'] = {'status':'unavailable',
            'readOnly':True,'realOrders':False,
            'productProfitVerified':False,'reason':'independent-paper-report-unavailable'}
    try:
        with conn.transaction():
            conn.execute("SET LOCAL statement_timeout='500ms'")
            result['confirmedScenarioShadow'] = __import__('confirmed_scenario_shadow').report(conn)
            conn.execute("SET LOCAL statement_timeout='3s'")
    except Exception:
        result['confirmedScenarioShadow'] = {'status':'unavailable','realOrders':False}
    try:
        with conn.transaction():
            conn.execute("SET LOCAL statement_timeout='700ms'")
            result['entryOpportunityStudy'] = __import__('entry_opportunity_study').report(conn)
    except Exception:
        result['entryOpportunityStudy'] = {'status':'unavailable','realOrders':False}
    try:
        with conn.transaction():
            conn.execute("SET LOCAL statement_timeout='500ms'")
            result['shortRegimeStudy'] = __import__('gold_short_scenarios').report(conn)
            conn.execute("SET LOCAL statement_timeout='3s'")
    except Exception:
        result['shortRegimeStudy'] = {'status':'unavailable','realOrders':False,
                                      'reason':'short-regime-report-unavailable'}
    try:
        with conn.transaction():
            conn.execute("SET LOCAL statement_timeout='500ms'")
            result['koDistanceStudy'] = __import__('gold_ko_distance_cohorts').report(conn)
            conn.execute("SET LOCAL statement_timeout='3s'")
    except Exception:
        result['koDistanceStudy'] = {'status':'unavailable','realOrders':False,
                                      'reason':'ko-distance-report-unavailable'}
    try:
        with conn.transaction():
            conn.execute("SET LOCAL statement_timeout='500ms'")
            result['koLeverageStudy'] = __import__('gold_intraday_ko_leverage').report(conn)
            conn.execute("SET LOCAL statement_timeout='3s'")
    except Exception:
        result['koLeverageStudy'] = {'status':'unavailable','realOrders':False,
                                     'reason':'ko-leverage-report-unavailable'}
    result['shadowStudies']['entryExitComparison'] = comparison
    try:
        with conn.transaction():
            conn.execute("SET LOCAL statement_timeout='700ms'")
            early_spot = __import__('early_warning_spot_study').report(conn)
            conn.execute("SET LOCAL statement_timeout='3s'")
    except Exception:
        early_spot = {'status':'unavailable','reason':'early-spot-report-unavailable',
                      'readOnly':True,'realOrders':False,'productReturnVerified':False}
    result['shadowStudies']['earlyWarningSpotStudy'] = early_spot
    return result


def comparison_gap_evidence(conn, samples):
    """Bounded SELECT-only archive probes, isolated from live heartbeats."""
    evidence={}
    probes=(('spotGapArchive','paper_gap_archive','report'),
            ('analysisGapArchive','paper_gap_analysis_archive','report'),
            ('paperInputArchive','paper_input_evidence','report'),
            ('paperInputLatest','paper_input_evidence','latest'))
    for key,module,method in probes:
        try:
            with conn.transaction():
                conn.execute("SET LOCAL statement_timeout='500ms'")
                fn=getattr(__import__(module),method)
                evidence[key]=fn(conn) if method=='latest' else fn(conn,samples)
                conn.execute("SET LOCAL statement_timeout='3s'")
        except Exception:
            evidence[key]={'status':'unavailable','readOnly':True,'reason':'archive-inspection-unavailable'}
    return evidence


def comparison_status(conn, portfolios):
    """Independent bounded stored evidence; never hides live simulation status."""
    comparison = __import__('comparison_health').report(conn)
    blocks = entry_block_evidence(conn, portfolios)
    samples = []
    for profile in portfolios.POLICIES:
        table = portfolios.names(profile)['bob_paper_cases']
        try:
            with conn.transaction():
                conn.execute("SET LOCAL statement_timeout='500ms'")
                rows = conn.execute(
                    f'SELECT payload FROM {table} ORDER BY started_at DESC LIMIT 5'
                ).fetchall()
                conn.execute("SET LOCAL statement_timeout='3s'")
            recent = {'status':'observed',
                'scope':'latest-five-not-complete-history',
                'items':[project(paper_case_review.project_case(row[0], profile), CASE)
                         for row in rows]}
        except Exception:
            recent = {'status':'unavailable',
                'reason':'bounded-case-evidence-read-unavailable'}
        forward=None
        forward_status='unavailable'
        try:
            control_table=portfolios.names(profile)['bob_paper_control']
            with conn.transaction():
                conn.execute("SET LOCAL statement_timeout='500ms'")
                saved_forward=conn.execute(f"SELECT payload->'forwardValidation' FROM {control_table} WHERE id=1").fetchone()
                forward=saved_forward[0] if saved_forward and isinstance(saved_forward[0],dict) else None
                conn.execute("SET LOCAL statement_timeout='3s'")
            forward_status='observed' if forward else 'not-started'
        except Exception:
            # Optional validation metrics cannot hide readable case evidence.
            pass
        phase=shape('cases','netEur','grossEur','wins','expectancyEur','profitFactor','meanSourceAgeMs','lastAt')
        samples.append({'profile':profile, 'recentCases':recent,'forwardValidationStatus':forward_status,
            'forwardValidation':project(forward,shape('version','startedAt','validationAt','excluded',
                'actualNetKnown','strategyWinnerConfirmed','automaticPolicyChanges',calibration=phase,validation=phase)) if recent.get('status')=='observed' and forward else None})
    gap_evidence = comparison_gap_evidence(conn,samples)
    gap_evidence['historicalReview'] = __import__('paper_gap_triage').assess_archived(
        gap_evidence)
    partial = (comparison.get('status') == 'partial'
               or blocks.get('status') == 'unavailable'
               or any(row['recentCases']['status'] == 'unavailable'
                      for row in samples))
    return {'status':'partial' if partial else 'observed',
            'readOnly':True, 'realOrders':False,
            'observedAt':datetime.now(timezone.utc).isoformat(),
            'comparisonHealth':comparison,
            'entryBlockEvidence':blocks,
            'accountSamples':samples,
            'gapEvidence':gap_evidence,
            'scope':'bounded-stored-comparisons-and-latest-case-evidence',
            'note':'Stored evidence is not a completed study, executable trade or profit proof.'}


# Projection schemas are explicit: credentials, raw logs, subscription endpoints,
# document bodies, receipt identifiers and arbitrary nested payloads never pass.
def clean_text(value):
    value = re.sub(r'https?://[^\s<>"\']+', '[URL omitted]', value)
    value = re.sub(r'(?i)(?:bearer\s+\S+|(?:boa_|bor_|boc_|sk-)[A-Za-z0-9_-]+)', '[redacted]', value)
    value = re.sub(r'(?i)(password|token|secret|api[_-]?key|authorization)\s*[:=]\s*[^\s,;]+', r'\1=[redacted]', value)
    return value[:300]


def project(value, schema):
    if isinstance(schema, list):
        return [project(v, schema[0]) for v in value[:20]] if isinstance(value,list) else []
    if isinstance(schema, dict):
        value = value if isinstance(value,dict) else {}
        return {k: project(value.get(k), shape) for k,shape in schema.items()}
    return fields({'value':value}, ('value',)).get('value')


def shape(*keys, **nested):
    return {**dict.fromkeys(keys), **nested}


CASE = shape('performanceEligible','performanceExclusionReason','modelSettlementGrossPct','status','startedAt','closedAt','lastAt','direction','modelOnly','netReturnKnown','productReturnKnown','productGrossPct','goldR','capitalMode','ledgerCostsDebited','ledgerFeesEur','ledgerSlippageEur','ledgerModelNetEur',
    evidenceChain=shape('version','sourceAt','startedAt','complete','performanceExcluded','pushLinkVerified','brokerExecutionVerified','note', stages=[shape('label','observed')]),
    administrativeReview=shape('status','label','decidedAt','caseReviewId','resultVerified','reopenOnlyWithOriginalEvidence'),
    ledgerCostModel=shape('version','feeEurPerOrder','slippageBpsPerSide','extraHoldingBpsPerDay'),
    events=[shape('kind','at','recordedAt','reason')])

INDICATORS = shape('timeframe','closedInputBars','firstInputOpenTime','lastInputOpenTime','score','rsi','macd','sig','hist','atr','adx','ema20','ema50','ema200','R','at','e20','e50','e200','trend','trend2','bbPos','bbp','momentum')
PLAN = shape('available','reason','dir','entry','stop','target','computedAt','dataAt','currency','method','stale')
EARLY_WARNING = shape('version','monitoring','available','state','direction','checkedAt','signalBarAt','expiresAt','invalidationPrice','extensionRisk','comparisonOnly','affectsApproval','reason')
ANALYSIS = shape('ready','priceFresh','dataAt','analysisBarAt','price','direction','baseDirection','mtf','score','atr','macd','signal','decisionReason','ruleVersion','suggestedStop','suggestedTarget',
    analysisRequestedAt=None,analysisCompletedAt=None,
    entryPlanState=shape('state','code','reason'),
    entryPreparation=shape('state','direction','sourceAt','signalBarAt','reason','entryApproved','productApproved','positionSize',
        plan=shape('kind','direction','entry','stop','target','unit','source','experimental')),
    earlyWarning=EARLY_WARNING, analysisSnapshot=INDICATORS, trendContext=shape('available','direction','intact','reason'),
    entryTimingGate=shape('allowed','reason','status','available','version','setup',
        'deviationAtr','impulseAtr','signalAgeMinutes','atr5m','barAt','priceAt',
        'freshContinuation','freshContinuationAt','minutesSinceFiveClose','pullbackReset',
        continuationChecks=shape('recentClosedBar','distanceWithinTwoAtr','impulseWithinLimit',
            'previousCandleAligned','latestCandleAligned','previousCloseProgress',
            'closedBreakout','minimumFollowThrough','spotHoldsBreakout')),session=shape('phase','entryAllowed','reason'),
    dmi=shape('available','mode','direction','reason',
        frames={tf:shape('available','adx','plusDI','minusDI','direction','reason','barAt','confirmedClosedBars','lastOriginalBarAt','inputSource','inputKind','derivedFrom','nativeConfirmedClosedBars','recoveryCalculatedAt',
            nativeBoundary=shape('previousOpenAt','nextOpenAt','missingIntervals','previousSource','nextSource','reason'),
            boundary=shape('previousOpenAt','nextOpenAt','missingIntervals','previousSource','nextSource','reason'))
                for tf in ('5m','15m','1h')},
        partialHourModel=shape('available','version','modelOnly','tradeApproved','source','derivedFrom','exactDerivedHours','estimatedHours','missingChildSlots','firstHourAt','lastHourAt','lastOriginalChildAt','calculatedAt','assumption','sensitivityStable','reason',
            scenarios=[shape('multiplier','adx','plusDI','minusDI','direction')])),continuedPlan=PLAN)
PRODUCT_PROFIT_EVIDENCE = shape('status','source','dataAt','profitGross','peakGross','peakAt','givebackGross','givebackState','declines','givebackAlert','urgentPeakAt','netProfit','netPeak','netStatus','brokerVerified','modelStopChanged')
ACQUISITION_EVIDENCE=shape('status','quoteAt','fxAt','fxOriginalClockVerified','beforeSaleCostsCHF','peakBeforeSaleCostsCHF','givebackBeforeSaleCostsCHF','breakEvenBeforeSaleCostsProduct','spreadCHF','acquisitionTotalCHF','acquisitionFeesCHF','indicativeBidProceedsCHF','indicativeAskValueCHF','bidAskSpreadProduct','spreadAlreadyInBid','acquisitionFeesAlreadyInTotal','exitFeeBudgetBeforeLossCHF','exitFeesCHF','netProfitCHF','brokerVerified','saleCostsKnown','purchaseEvidence','netStatus')
TRADE_TREND_EVIDENCE=shape('phase','comparisonOnly','affectsApproval','reversalConfirmed',frames={tf:shape('available','direction','source','closeAt','count','derivedFrom','meanTrueRangeGold','trueRangeCount') for tf in ('1m','5m','15m','30m')})
EXIT_PROTECTION_EVIDENCE=shape('version','status','dataAt','earlyOpposition','trendPhase','trendProtection','rangeSource','rangeAt','minuteCloseAt','meanTrueRangeGold','currentR','peakR','bufferGold','candidateGoldStop','modelStopGold','modelStopChanged','brokerVerified','reversalConfirmed')
CACHED_STOP_REVIEW=shape('status','brokerVerified','activeStopVerified','modelStop','cachedStop','difference','originalStatusAt','coverageVerified','ordersPlaced','orderType','retrievedAt','positionsSourceAt','currency')
STOP_COST_GAP=shape('status','modelStop','observedBid','breakEvenBeforeSaleCostsProduct','belowAcquisitionCost','distanceToAcquisitionCost','modelStopChanged','brokerVerified','saleCostsKnown')
STATE = shape('healthy','dataStatus','direction','mtf','journalCheckedAt','portfolioPendingCount','portfolioAcceptedCount',lastAnalysis=ANALYSIS,
    continuedCalculation=shape('available','stale','marketClosed','computedAt','dataAt','price','score','analysisBarAt','stopDistance','targetDistance','targetStatus','productEstimate',plan=PLAN),
    productProfitEvidence=PRODUCT_PROFIT_EVIDENCE,acquisitionEvidence=ACQUISITION_EVIDENCE,tradeTrendEvidence=TRADE_TREND_EVIDENCE,exitProtectionEvidence=EXIT_PROTECTION_EVIDENCE,cachedStopReview=CACHED_STOP_REVIEW,stopCostGap=STOP_COST_GAP,tradePause=shape('status','checkedAt','currentQuoteVerified'),
    trade=shape('dir','entry','stop','target','initialRisk'),
    pushHistory=[shape('at','kind','outcome','reason',events=[None])])
_analysis_lock = threading.Lock()
_analyses = {}


def observe_analysis(result, timeframe):
    """Passive capture after an existing evaluator run; never starts a calculation."""
    if timeframe not in ('1m','5m','15m','30m','1h','4h'):
        timeframe = 'unknown'
    value = project(result, ANALYSIS)
    snapshot = value['analysisSnapshot']
    for name, original in (('rsi', 'R'), ('atr', 'at'), ('ema20', 'e20'),
                           ('ema50', 'e50'), ('ema200', 'e200')):
        if snapshot[name] is None and type(snapshot[original]) in (int, float):
            snapshot[name] = snapshot[original]
    with _analysis_lock:
        _analyses[timeframe] = {'capturedAt':time.time(), 'result':value}


def analysis_snapshot():
    with _analysis_lock:
        import copy
        values = copy.deepcopy(_analyses)
    return {'status':'observed' if values else 'unavailable', 'timeframes':values,
            'availabilityReason':None if values else 'no-evaluation-observed-in-this-process',
            'scope':'actual-evaluator-results-since-process-start-not-recomputed'}


def stored_details(conn, trades_only=False):
    """Bounded SELECTs in savepoints isolate unavailable tables. No repair calls."""
    def rows(sql, schema, *, decision_archive=False):
        with conn.transaction():
            values = conn.execute(sql).fetchall()
        if decision_archive:
            import cold_decision_products
            values = [(cold_decision_products.resolve(conn,row[0],row[1]),) for row in values]
        return {'status':'observed','items':[project(row[0],schema) for row in values],
                'bounded':True, 'emptyMeans':'no-stored-observations'}
    trade_readers = {
        'tradeMonitoring':lambda:rows("SELECT jsonb_build_object('updatedAt',updated_at,'active',active,'direction',snapshot->'dir','product',snapshot->'product','state',state) FROM bob_real_trades ORDER BY updated_at DESC LIMIT 10",
            shape('updatedAt','active','direction',product=shape('isin','currency','entry'),state=STATE)),
        'tradeEvents':lambda:rows("SELECT jsonb_build_object('at',recorded_at,'kind',kind,'evidence',payload) FROM bob_real_trade_events ORDER BY seq DESC LIMIT 20",
            shape('at','kind',evidence=shape('at','outcome','error','delivery','dataAt','price','direction','decisionReason','suggestedStop','suggestedTarget','portfolioManaged',analysisSnapshot=INDICATORS,productProfitEvidence=PRODUCT_PROFIT_EVIDENCE,acquisitionEvidence=ACQUISITION_EVIDENCE,tradeTrendEvidence=TRADE_TREND_EVIDENCE,exitProtectionEvidence=EXIT_PROTECTION_EVIDENCE,cachedStopReview=CACHED_STOP_REVIEW,stopCostGap=STOP_COST_GAP))),
        'pushObservations':lambda:rows("SELECT jsonb_build_object('updatedAt',updated_at,'generalEnabled',general_enabled,'tradeEnabled',trade_enabled,'activeTrade',active_trade,'state',background_state) FROM subscriptions ORDER BY updated_at DESC LIMIT 10",
            shape('updatedAt','generalEnabled','tradeEnabled','activeTrade',state=STATE)),
    }
    if trades_only:
        return collect(trade_readers)
    def gap_models():
        import model_gap_review
        with conn.transaction():return model_gap_review.report(conn)
    def research_report(conn):
        from research_readout import read
        with conn.transaction():return read(conn)
    def daily_report():
        from gold_research_daily import diagnostic_summary
        with conn.transaction():
            conn.execute("SET LOCAL statement_timeout='1500ms'")
            conn.execute("SET LOCAL lock_timeout='200ms'")
            return diagnostic_summary(conn)
    return collect({
        'intradayDaily':daily_report,
        'gapModels':gap_models,
        'decisionArchive':lambda:rows("SELECT id,payload FROM bob_decision_audit ORDER BY recorded_at DESC LIMIT 20",
            shape('recordedAt','barAt','priceAt','price','direction','baseDirection','shadowDirection','reason','score','ruleVersion','build','origin','marketEvaluable',
                decisionContext=shape('version','ready','priceFresh',indicators=shape('timeframe','barAt','score','rsi','macd','signal','hist','atr','adx','ema20','ema50','ema200','bbPos'),
                    entryTiming=shape('allowed','reason','status'),session=shape('entryAllowed','reason','phase'),dmi=shape('available','mode','direction','reason')),
                indicators=INDICATORS,gateReasons=[None],plan=shape('kind','direction','entry','stop','target','unit','at')),decision_archive=True),
        **trade_readers,
        'learning':lambda:research_report(conn),
        'researchMedia':lambda:rows("SELECT jsonb_build_object('video',video_id,'updatedAt',updated_at,'frameAttempt',frame_attempt,'summaryAttempt',summary_attempt,'frameStatus',frame_status,'summaryError',summary_error,'summaryFailures',summary_failures,'frames',frames,'summary',summary) FROM bob_research_enhancements ORDER BY updated_at DESC LIMIT 10",
            shape('video','updatedAt','frameAttempt','summaryAttempt','frameStatus','summaryError','summaryFailures',
                frames=[shape('at','requestedAt','isCover','userProvided','width','height')],
                summary=shape('kind','model','partial',visualNotes=[shape('at','kind','reason')]))),
        'repairs':lambda:__import__('operations_ledger').details() if __import__('operational_journal').enabled() else rows("SELECT jsonb_build_object('at',event_at,'recordedAt',recorded_at,'kind',kind,'code',code) FROM bob_self_heal_events ORDER BY recorded_at DESC LIMIT 20",
            shape('at','recordedAt','kind','code')),
    })


def simulation_evidence_snapshot(simulation, comparison=None):
    """Bounded read-only evidence about recent virtual cases, never broker fills.

    Correlate exact *recorded* gap event clocks across independently simulated
    profiles; a repeated clock is not another source outage or original price.
    Only fixed reason codes are projected; raw messages are not exported.
    """
    if not isinstance(simulation,dict) or simulation.get('status')!='observed':
        source = simulation if isinstance(simulation,dict) else {}
        admission = source.get('reportAdmission')
        result = {'status':'unavailable','readOnly':True,
                  'reason':'simulation-source-unavailable',
                  'sourceStatus':source.get('status')
                      if source.get('status') in ('partial','unavailable') else 'unavailable',
                  'reportAdmission':fields(admission, (
                      'activeLoads','capacityTimeouts','queueFull','joiningTimeouts',
                      'activeReportClass','activeReportAgeSeconds','lastCapacityAt',
                      'lastCapacityWaitingClass','lastCapacityActiveClass',
                      'lastCapacityActiveAgeSeconds'))}
        if source.get('reason') == 'simulation-preparation-window':
            result['sourceReason'] = source['reason']
        return result
    simulation=dict(simulation)
    archives=(comparison or {}).get('gapEvidence') if isinstance(comparison,dict) else None
    if isinstance(archives,dict):
        for key in ('spotGapArchive','analysisGapArchive','paperInputArchive','paperInputLatest'):
            if isinstance(archives.get(key),dict):simulation[key]=archives[key]
    accounts=simulation.get('accounts')
    if not isinstance(accounts,list) or not accounts:
        return {'status':'unavailable','readOnly':True,
                'reason':'simulation-accounts-unavailable'}
    evidence=[]
    gap_times={}
    reason_counts={'missing-current-market':0,'bar-gap-over-90s':0,'unclassified':0}
    missing_recorded_time=0
    sampled_inconclusive=0
    from paper_gap_archive import MAX_ACCOUNT_SAMPLES
    for account in accounts[:MAX_ACCOUNT_SAMPLES]:
        if not isinstance(account,dict):
            continue
        record=account.get('recentCases')
        observed=(isinstance(record,dict) and
                  record.get('status')=='observed' and
                  isinstance(record.get('items'),list))
        cases=record['items'][:5] if observed else []
        kinds={'open':0,'closed':0,'inconclusive':0,'other':0}
        data_gaps=deferred=terminal=administratively_closed=0
        for c in cases:
            if not isinstance(c,dict):
                kinds['other']+=1
                continue
            status=c.get('status')
            administratively_closed += int((c.get('administrativeReview') or {}).get('status') == paper_case_review.STATUS)
            kinds[status if status in ('open','closed','inconclusive') else 'other']+=1
            events=[e for e in (c.get('events') or [])[-40:] if isinstance(e,dict)]
            event_kinds=[e.get('kind') for e in events]
            data_gaps+=int('data-gap' in event_kinds)
            deferred+=int('deferred-sale' in event_kinds)
            terminal+=int(any(kind in ('product-terminated','knockout-confirmed',
                                        'ko-barrier-crossed-observed') for kind in event_kinds))
            if status!='inconclusive':
                continue
            sampled_inconclusive+=1
            for event in events:
                if event.get('kind')!='data-gap':
                    continue
                reason=event.get('reason')
                if reason=='Aktuelle Goldkursabdeckung fehlt; kein belegter Ausstieg':
                    code='missing-current-market'
                elif reason=='Goldkurslücke über 90 Sekunden; Reihenfolge unbekannt':
                    code='bar-gap-over-90s'
                else:
                    code='unclassified'
                reason_counts[code]+=1
                recorded=event.get('recordedAt')
                if type(recorded) not in (int,float) or not math.isfinite(recorded) or recorded<=0:
                    missing_recorded_time+=1
                    continue
                item=gap_times.setdefault(recorded,{'recordedAt':recorded,
                    'affectedVirtualCases':0,'reasonCodes':set()})
                item['affectedVirtualCases']+=1
                item['reasonCodes'].add(code)
        identity=fields(account,('profile','status','checkedAt','enabled'))
        evidence.append({**identity,
            'sampleStatus':'observed' if observed else 'unavailable',
            'sampleSize':len(cases),'counts':kinds,
            'administrativelyClosed':administratively_closed,
            'openOutcomeReviews':kinds['inconclusive']-administratively_closed,
            'casesWithRecordedDataGap':data_gaps,
            'casesWithRecordedDeferredSale':deferred,
            'casesWithRecordedTerminationEvidence':terminal,
            'netProductReturnsVerified':False,
            'note':'Only latest five sanitized virtual cases; event lists can be truncated. '
                   'No past-case totals, original quote proof, executed trade or return validation.'})
    clusters=[{'recordedAt':v['recordedAt'],
               'affectedVirtualCases':v['affectedVirtualCases'],
               'reasonCodes':sorted(v['reasonCodes'])}
              for v in sorted(gap_times.values(),key=lambda item:item['recordedAt'])]
    return {'status':'observed' if evidence else 'unavailable',
            'readOnly':True,'realOrders':False,'accountSamples':evidence,
            'spotGapArchive':project(simulation.get('spotGapArchive'),
                shape('status','readOnly','realOrders','source','windowSeconds',
                    'sampledDistinctClocks','totalDistinctClocks','truncated',
                    'note','reason',
                    counts=shape('nearbyOriginal','notObservedNearEvent',
                                 'outsideRetention','futureEvent','queryUnavailable'),
                    items=[shape('eventAt','state','nearestSourceAt',
                                 'deltaSeconds','timeRelation')])),
            'analysisGapArchive':project(simulation.get('analysisGapArchive'),
                shape('status','readOnly','realOrders','windowSeconds',
                    'sampledDistinctClocks','totalDistinctClocks','truncated',
                    'scope','note','reason',
                    counts=shape('nearby15mAnalysis','readyFresh15mAnalysis',
                                 'no15mAnalysisInWindow','outsideRetention','queryUnavailable',
                                 'candidateLimitReached'),
                    items=[shape('eventAt','state','analysisAt','timeRelation',
                                 'deltaSeconds','ready','priceFresh',
                                 'sourceAgeAtAnalysisSeconds')])),
            'gapCorrelation':{
                'sampledInconclusiveCases':sampled_inconclusive,
                'gapEventReasonCounts':reason_counts,
                'distinctRecordedGapInstants':len(clusters),
                'repeatedGapInstants':sum(1 for v in clusters if v['affectedVirtualCases']>1),
                'gapEventsWithoutRecordedAt':missing_recorded_time,
                'recentRecordedGapInstants':clusters[-10:],
                'scope':'exact-recordedAt-correlation-in-last-five-cases-per-account',
                'note':'Distinct recorded event clocks, not independent outages. '
                       'A reason classification does not prove root cause or missing trade price.'},
            'paperInputLatest':project(simulation.get('paperInputLatest'),
                shape('status','readOnly','realOrders','sessionMode','state',
                      'observedAt','ageSeconds','profilesObserved',
                      'profilesChecked','profilesFreshReady','profilesExpected',
                      'scope','note','reason',
                      profiles=[shape('profile','outcome','ready','priceFresh',
                                      'originalDataAt','originalBarAt',
                                      'sourceAgeAtCaptureSeconds')])),
            'paperInputArchive':project(simulation.get('paperInputArchive'),
                shape('status','readOnly','realOrders','windowSeconds','sampledDistinctClocks',
                    'totalDistinctClocks','truncated','scope','note','reason',
                    counts=shape('workerInputNearby','noWorkerCaptureNearby','outsideRetention',
                        'queryUnavailable','nearbyProfileInputFresh','nearbyProfileInputUnfreshOrError'),
                    items=[shape('eventAt','state','capturedAt','timeRelation','deltaSeconds',
                        profiles=[shape('profile','outcome','ready','priceFresh','dataAt','barAt')])])),
            'gapReview':__import__('paper_gap_triage').assess(
                {'recentRecordedGapInstants':clusters[-10:],
                 'sampleCoverage': ('observed' if evidence and
                                    len(evidence)==len(accounts[:MAX_ACCOUNT_SAMPLES]) and
                                    all(item['sampleStatus']=='observed' and
                                        item['counts']['other']==0 and
                                        item['casesWithRecordedDataGap']==0
                                        for item in evidence)
                                    else 'incomplete')},
                simulation.get('spotGapArchive'),simulation.get('analysisGapArchive'),
                simulation.get('paperInputArchive')),
            'scope':'bounded-paper-case-evidence-not-fills-or-profit',
            'note':'A source data-gap cannot be repaired by interpolation or re-dating quotes.'}



def new_feature_snapshot(areas, *, mobile_asset_loaded=False):
    """Passive read coverage for newly added Bob functions, not proof of client operation.

    No browser interaction, device connection, evaluator execution or broker call.
    Existing cached diagnostics are the only dynamic inputs. A missing saved
    self-review is explicitly unknown, even when research ran successfully.
    """
    areas = areas if isinstance(areas, dict) else {}
    reports = (areas.get('strategyReport') or {}).get('items') or []
    latest = next((row for row in reports if isinstance(row, dict)), None)
    latest_report = (latest or {}).get('report') or {}
    cycle = latest_report.get('learningCycle') if isinstance(latest_report, dict) else None
    raw_review = cycle.get('selfReview') if isinstance(cycle, dict) else None
    verified_review = isinstance(raw_review, dict) and raw_review.get('mode') == 'RESEARCH_ONLY'
    review = project(raw_review, shape(
        'mode', 'status', 'confidence', 'reason', 'sessions', 'trades',
        'baselineTrades', 'liveRuleChanged', 'automaticOrder',
        'productNetValidated', 'actionable')) if verified_review else None

    runtime = areas.get('runtime') if isinstance(areas.get('runtime'), dict) else {}
    snaptrade = runtime.get('snaptradePersonal') if isinstance(runtime.get('snaptradePersonal'), dict) else {}
    return {
        'status': 'observed',
        'scope': 'read-coverage-only-not-feature-health-or-trade-approval',
        'androidCompanion': {
            'runtime': 'not-observable',
            'voiceCommands': 'not-observable',
            'screenshotSeries': 'not-observable',
            'remotePairing': 'not-implemented',
            'deviceConsentRequired': True,
            'note': 'Phone-local actions are not transmitted to this server diagnostic. '
                    'No authenticated remote Android pairing exists.'
        },
        'unifiedMobileWorkspace': {
            'serverAsset': 'loaded' if mobile_asset_loaded else 'unavailable',
            'browserSession': 'not-observable',
            'lastClientAction': None,
            'note': 'Server asset presence does not prove browser or handset behavior.'
        },
        'researchSelfReview': {
            'status': 'observed' if verified_review else 'unavailable',
            'sourceReportAt': fields(latest, ('calculatedAt',)).get('calculatedAt'),
            'reason': None if verified_review else
                      'No self-review in latest persisted research report; do not infer completion.',
            'result': review,
        },
        'snaptradeReadOnly': {
            'connectionCode': fields(snaptrade, ('code',)).get('code'),
            'dataFresh': snaptrade.get('fresh') is True,
            'tradingEnabled': False,
            'liveBrokerQuotes': False,
            'sourceRole':'depot-history-and-issuer-observations-only',
            'directDegiroSync': fields(areas.get('degiroSync'), ('code','status','running')),
            'note': 'SnapTrade holdings and separate issuer observations are not '
                    'DEGIRO executable live quotes. Direct DEGIRO read sync is separate '
                    'and never starts merely because SnapTrade responds.'
        }
    }


def research_snapshot(value):
    return project(value,shape('mode','automaticRefresh','refreshing','refreshError','checkedAt','fresh','successfulFeeds','intervalSeconds','videosFound','videosAnalyzed','mcoOutlook','mcoReason','accessFallback',
        restrictedUploads=[shape('title','publishedAt','transcriptAccess')],
        sources=[shape('id','status','checkedAt','scanned','relevant','error')],
        items=[shape('title','publishedAt','outlook','current','coverage','transcriptAnalyzed','trustedTranscript','transcriptAccess','transcriptProvider','transcriptLanguage','transcriptWords','analysisStatus','error','publicFallback','accessNote',
            enhancements=shape('summaryStatus','frameStatus',frames=[shape('at','isCover','width','height')],summary=shape('kind','partial')), 
            visualAnalysis=shape('status','method','framesAnalyzed','reason'),frames=[shape('at','status','source')])]))


def product_snapshot(value):
    return project(value,shape('status','lastCheckedAt','listUploadedAt','total','incomplete','needsHelp','readOnly','degiroConnected',
        items=[shape('isin','direction','state','source','quoteSourceAt','leverageSourceAt','dataQuoteSource','dataQuoteKind','nativeCurrency','tradeApproved','identityEvidence',
            missing=[None],messages=[None],sourceRecovery=[shape('stage','state','scope','retryAfterSeconds')],
            leverageObservation=shape('value','leverage','source','at','current','calculated','method','kind','researchOnly','label'),
            timeEvidence=shape('leverageBasis', terms={key:shape(
                'at','dateText','reviewedAt','sourceField','sourceTimeRaw',
                'conditionVerified','validityUnconfirmed','validityBasis','policyAccepted',
                'policyObservedAt','policyValidUntil') for key in ('ko','strike')}),
            sourceObservations=[shape('source','at','bidAt','askAt','bid','ask','currency','kind','priceKind','isExecutableQuote')],
            fieldRecovery=shape('status','state','source','checkedAt','reason',
                conflicts=[None], unresolvedConflicts=[None],
                sourceDecisions={key:shape('state','reason','source','dateText',
                    'sourceTimeRaw','primaryValue','referenceValue')
                    for key in ('ko','strike','ratio','currency')}))]))


def summary(areas):
    findings=[]
    def walk(value,path):
        if isinstance(value,list):
            for i,item in enumerate(value[:20]):walk(item,path+'.'+str(i))
            return
        if not isinstance(value,dict):return
        state=value.get('status',value.get('state'))
        if state == 'conflict' and path.endswith('.fieldRecovery'):
            conflict_fields=value.get('conflicts') or []
            decisions=value.get('sourceDecisions') or {}
            if (conflict_fields and not value.get('unresolvedConflicts') and isinstance(decisions,dict)
                and all(isinstance(decisions.get(k),dict) and decisions[k].get('state')=='dated-issuer-selected' for k in conflict_fields)):
                state='differences-explained'
        if state == 'inconclusive' and (value.get('administrativeReview') or {}).get('status') == paper_case_review.STATUS:
            return
        if state in ('unavailable','stale','degraded','failed','retry','partial','wrong-basis','invalid-ohlc','recent-gap','missing','insufficient','incomplete','conflict','inconclusive','recurred'):
            finding = {'area':path,'state':state}
            if value.get('reason') == 'omitted-response-size-limit':
                finding['meaning'] = 'response-size-omission-not-source-failure'
                finding['sourceStatus'] = value.get('sourceStatus', 'unknown')
            findings.append(finding)
        if path.endswith('.dmi') and value.get('available') is False:
            findings.append({'area':path,'state':'incomplete'})
        if (path.startswith('products.items.') and '.timeEvidence.terms.' in path
                and value.get('validityUnconfirmed') is True):
            # The audit already validated exact ISIN/source/value coherence.
            # Preserve the missing issuer date, but distinguish a currently
            # accepted user-policy series from an actual missing proof.
            accepted = False
            try:
                observed = datetime.fromisoformat(value.get('policyObservedAt', '').replace('Z', '+00:00')).timestamp()
                until = datetime.fromisoformat(value.get('policyValidUntil', '').replace('Z', '+00:00')).timestamp()
                accepted = (value.get('policyAccepted') is True
                            and value.get('validityBasis') == 'declared-series-v1'
                            and 0 < until - observed <= 8 * 3600
                            and observed <= time.time() < until)
            except (TypeError, ValueError, AttributeError, OverflowError):
                pass
            findings.append({'area':path,'state':'observed' if accepted else 'incomplete',
                             'meaning':('accepted-series-original-issuer-date-unavailable' if accepted
                                        else 'original-term-validity-unconfirmed')})
        for key,item in value.items():
            # The outage event log is historical evidence. Its old "stale" /
            # "incomplete" transitions must not be counted as LIVE alerts.
            # Keep history in the report and current source state above.
            if key == 'events' and path.startswith('sourceReliability.sources.'):
                continue
            if isinstance(item,(dict,list)):walk(item,path+'.'+key)
    for name,area in areas.items():walk(area,name)
    # A stale *backup* is not the same as a broken selected candle source.
    # Keep both observations, annotate their roles without falsely clearing any
    # actual source fault. Inconclusive paper cases are not realised losses.
    active = {}
    market = areas.get('market') if isinstance(areas.get('market'),dict) else {}
    for frame,candle in (market.get('candles') or {}).items():
        if not isinstance(candle,dict):continue
        integrity = candle.get('integrity') or {}
        name = str((integrity if isinstance(integrity,dict) else {}).get('source')
                   or (candle.get('last') or {}).get('source') or '').lower()
        active[str(frame)] = ('biquote' if 'biquote' in name else
                              'xaus' if 'xaus' in name else 'unknown')
    for item in findings:
        path=item['area']
        if path.startswith('sourceReliability.sources.'):
            parts=path[len('sourceReliability.sources.'):].split('/')
            if len(parts)>=2 and parts[0] in ('xaus','biquote'):
                current=active.get(parts[1],'unknown')
                item['sourceRole']='selected' if current==parts[0] else (
                    'alternate' if current!='unknown' else 'undetermined')
        if path.startswith('market.candles.') and path.endswith('.integrity'):
            session = market.get('sessionMode')
            if session in ('preparation', 'night', 'weekend'):
                item['sessionMode'] = session
                item['meaning'] = 'source-clock-stale-or-incomplete-outside-user-trading-window-not-proof-of-worker-outage'
        if path == 'analysis' and item['state'] == 'unavailable':
            # Web process may have no evaluator. Preserve warning without
            # claiming the separate process stopped running.
            observation = areas.get('analysis')
            if isinstance(observation, dict) and observation.get('availabilityReason') == 'no-evaluation-observed-in-this-process':
                item['meaning'] = 'no-local-evaluator-capture-not-a-confirmed-global-outage'
        if path.startswith('simulationAndPush.accounts.') and item['state']=='inconclusive':
            item['meaning']='paper-result-unconfirmed-not-a-realised-loss'
    for item in findings:
        if (item.get('meaning') == 'response-size-omission-not-source-failure'
                and item.get('sourceStatus') == 'observed'):
            item['severity']='info'
        elif item.get('meaning') == 'accepted-series-original-issuer-date-unavailable':
            item['severity']='info'
        elif item.get('sourceRole')=='alternate':
            item['severity']='info'
            item['meaning']='backup-source-unavailable-selected-feed-assessed-separately'
        else:item['severity']='warning'
    # One central read-only storage finding, derived solely from the existing
    # bounded storageBrief snapshot. No separate sender, push or live SQL.
    # Physical-volume thresholds and PostgreSQL logical-growth evidence must
    # remain distinct; neither grants compaction, deletion or migration.
    brief = areas.get('storageBrief') if isinstance(areas, dict) else None
    early = brief.get('earlyWarning') if isinstance(brief, dict) else None
    if isinstance(early, dict) and early.get('readOnly') is True:
        rotation = (brief.get('archive') or {}).get('rotationState')
        if rotation in ('verification-incomplete','scratch-insufficient','drive-version-changed',
                        'proof-incomplete','version-precondition-unavailable'):
            findings.insert(0, {'area':'storageBrief.archive','state':rotation,
                                'severity':'warning','meaning':'drive-backup-rotation-deferred'})
        drive_state = early.get('driveForecastState')
        if drive_state in ('below-upload-headroom', 'reserve-approaching', 'stale', 'unavailable'):
            findings.insert(0, {'area': 'storageBrief.earlyWarning', 'state': drive_state,
                                'severity': 'warning', 'meaning': 'drive-archive-capacity'})
        level = early.get('severity')
        growth = early.get('logicalGrowthState')
        if level in ('caution', 'action', 'high', 'emergency'):
            findings.insert(0, {
                'area':'storageBrief.earlyWarning',
                'state':'physical-volume-'+level,
                'severity':'warning',
                'meaning':'measured-render-volume-threshold-not-maintenance-authorization'})
        elif growth == 'rapid-logical-growth':
            findings.insert(0, {
                'area':'storageBrief.earlyWarning',
                'state':'rapid-logical-growth',
                'severity':'warning',
                'meaning':'postgres-logical-size-growth-not-physical-provider-volume'})
    return {'attention':findings[:40], 'assessment':'needs-attention' if any(x['severity']=='warning' for x in findings) else 'observed-only',
            'note':'A stale alternate quote source does not by itself prove the selected candle feed failed. Inconclusive paper results are not realised losses. Original timestamps remain authoritative.'}


def broker_sync_snapshot(value):
    """Operational session metadata only; never holdings or account identifiers."""
    result = fields(value, ('code', 'running', 'fresh', 'ageSeconds', 'authReason',
                            'intervalSeconds', 'liveOrdersEnabled', 'liveQuotes'))
    result['lastConnectionTest'] = fields(value.get('lastConnectionTest') if isinstance(value, dict) else None,
                                         ('code', 'checkedAt', 'authReason'))
    result['lastQuoteTest'] = fields(value.get('lastQuoteTest') if isinstance(value, dict) else None,
                                    ('code', 'checkedAt', 'authReason', 'twoSidedObserved', 'sourceTimesVerified', 'isExecutableQuote'))
    from degiro_readonly import safe_login_response
    result['loginResponse'] = safe_login_response(value.get('loginResponse') if isinstance(value, dict) else None)
    last_test = value.get('lastConnectionTest') if isinstance(value, dict) else None
    result['lastConnectionTest']['loginResponse'] = safe_login_response(last_test.get('loginResponse') if isinstance(last_test, dict) else None)
    snapshot = value.get('snapshot') if isinstance(value, dict) else None
    result['lastSuccessAt'] = fields(snapshot, ('observedAt',)).get('observedAt')
    result['status'] = ('fresh' if result.get('fresh') is True else
                        'stale' if result['lastSuccessAt'] else 'unavailable')
    # The optional DEGIRO SDK session is manually triggered and NOT the
    # connected SnapTrade read-only portfolio. Absence of SDK credentials
    # before any start attempt must not be reported as a broken live feed.
    if result.get('code') in ('NOT_STARTED', 'SETUP_REQUIRED') and not result['lastSuccessAt']:
        from degiro_readonly import status as sdk_status
        result['status'] = 'not-started' if sdk_status().get('ready') else 'not-configured'
        result['connectionKind'] = 'optional-direct-degiro-sdk-readonly'
    return result


# Stable, permission-preserving views of the *existing sanitized* report.
# They do not add database queries, OAuth grants, device access, or evaluations.
DIAGNOSTIC_FOCUS = ('overview', 'simulation', 'trades', 'signals',
                    'sources', 'research', 'repairs', 'mobile', 'products',
                    'storage')
_FOCUS_AREAS = {
    'storage': ('storageBrief',),
    'simulation': ('riskStudyBrief', 'confirmedScenarioShadow', 'independentIntradayPaper', 'modelPaperTrials', 'modelPlanAudit', 'newStudiesBrief', 'paperProfitEvidence', 'simulationRuntimeBrief', 'simulationEvidence', 'simulationAndPush', 'riskPaper', 'comparisonEvidence',
                   'comparisonHealth', 'entryBlockEvidence', 'background', 'collection',
                   'gapEvidence', 'diagnosticStageCoverage', 'diagnosticCaptureHandoff'),
    'sources': ('signalFreshness', 'market', 'sourceReliability', 'collection', 'background', 'analysis'),
    'research': ('intradayDailyReport', 'research', 'strategyResearch', 'strategyReport', 'newFeatures'),
    'mobile': ('androidTelemetry', 'androidReader', 'newFeatures', 'runtime', 'degiroSync', 'products'),
    'products': ('products', 'modelPlanAudit', 'degiroSync', 'gapEvidence'),
    'repairs': ('signalFreshness', 'selfHealing', 'problems', 'background', 'diagnosticTriage', 'operationsSummary',
                'healthCadence', 'diagnosticStageCoverage', 'diagnosticCaptureHandoff'),
    'trades': ('background', 'diagnosticTriage', 'holdingMonitor'),
    'signals': ('signalFreshness', 'analysis', 'background', 'diagnosticTriage', 'pushDeliveries',
                'diagnosticStageCoverage', 'diagnosticCaptureHandoff'),
}


def read_access_coverage(manifest):
    """Bounded diagnostic inventory with one dated, build-specific service-match acceptance.

    This is documentation coverage, not evidence that a feature works.
    Never exposes raw repository text, credentials or individual user data.
    """
    try:
        rows = manifest['tasks']
        ids = [row['id'] for row in rows]
        allowed = {'partial', 'planned', 'blocked-client', 'requires-device',
                   'verified-at-build', 'verified-at-sample'}
        if (manifest.get('schemaVersion') != 1 or manifest.get('total') != 100
                or len(rows) != 100 or sorted(ids) != list(range(1,101))
                or any(row.get('state') not in allowed or
                       row.get('verified') is not
                       (row.get('state') in ('verified-at-build', 'verified-at-sample'))
                       for row in rows)):
            raise ValueError('coverage manifest invalid')
        counts = {k:sum(row['state']==k for row in rows) for k in sorted(allowed)}
        # Check only code-owned, strictly relative named paths. Mere file
        # existence is not functional, integration or live verification.
        paths = [row.get('codeEvidence') for row in rows]
        if any(not isinstance(p, str) or not p or not re.fullmatch(r'[A-Za-z0-9_./-]+', p)
               or p.startswith('/') or any(s in ('', '.', '..') for s in p.split('/'))
               for p in paths):
            raise ValueError('coverage manifest invalid code path')
        root = Path(__file__).resolve().parent
        unique_paths = sorted(set(paths))
        present = sum((root / p).is_file() for p in unique_paths)
        # Structural graph: inspect source syntax only, never import or execute Bob
        # modules. Keep detailed paths in the code-owned inspector; the bounded
        # runtime report publishes aggregate counts, not source or secrets.
        try:
            from diagnoseziele_module_map import inspect as inspect_modules
            inventory = inspect_modules(root, rows)
            module_summary = {k: inventory.get(k) for k in (
                'status', 'moduleCount', 'goalCount', 'pythonModulesParsed',
                'javascriptModulesScanned', 'otherModulesNotParsed',
                'mappedDependencyEdges',
                'scope', 'limitations', 'individuallyVerified')}
        except Exception:
            module_summary = {'status': 'unavailable'}
        # Goal #2: compare only bounded repository-root module filenames
        # against the dated, read-only tree baseline. Never import discovered
        # modules, infer health or publish source filenames/secret contents.
        root_discovery = {'status':'unavailable', 'readOnly':True}
        try:
            import json
            from bob_source_module_inventory import inspect as inspect_root_modules
            baseline = json.loads(
                (root / 'Besser_werden/module_root_baseline_20261025.json')
                .read_text(encoding='utf-8'))
            root_discovery = inspect_root_modules(root, baseline, paths)
        except (OSError, TypeError, ValueError, KeyError):
            root_discovery = {'status':'unavailable', 'readOnly':True,
                              'reason':'module-baseline-not-readable'}
        # Candidate test names make the remaining 100 individual acceptance
        # tasks auditable. Presence is not proof of execution, coverage, runtime
        # correctness or a passing device test.
        test_evidence = {'status':'unavailable'}
        try:
            import json
            from diagnoseziele_testplan import assess as inspect_test_candidates
            mapped = json.loads((root/'Besser_werden/diagnoseziele_100_testzuordnung.json')
                .read_text(encoding='utf-8'))
            test_evidence = inspect_test_candidates(root, rows, mapped)
        except (OSError, ValueError, TypeError, KeyError):
            test_evidence = {'status':'unavailable', 'reason':'test-map-not-readable'}
        # Complete, non-authorizing Sunday/Monday handoff; no new SQL,
        # broker calls or device controls. Any absent plan stays unknown.
        work_split = {'status':'unavailable'}
        try:
            from diagnoseziele_work_split import assess as inspect_handoff
            work_plan = json.loads((root/'Besser_werden/sonntag_montag_100_plan.json')
                .read_text(encoding='utf-8'))
            work_split = inspect_handoff(rows, work_plan)
        except (OSError, ValueError, TypeError, KeyError):
            work_split = {'status':'unavailable',
                          'reason':'work-split-plan-missing-or-invalid'}
        # A historical acceptance is a narrow, independently observed
        # CI + two-service live-deployment sample, never automatic trade or
        # current runtime approval. Fail closed if any proof is malformed.
        import json
        from diagnoseziele_acceptance import assess as inspect_acceptance
        acceptance_data = json.loads(
            (root/'Besser_werden/diagnoseziele_100_abnahmen.json')
            .read_text(encoding='utf-8'))
        historical_acceptance = inspect_acceptance(rows, acceptance_data)
        if (historical_acceptance.get('status') != 'six-dated-independent-acceptances'
                or counts.get('verified-at-build') != 1
                or counts.get('verified-at-sample') != 5):
            raise ValueError('acceptance proof missing or inconsistent')
        # Dated evidence matrix is not an acceptance flag. Preserve original statuses.
        review = {'status':'not-available'}
        try:
            import json
            evidence = json.loads((root/'Besser_werden/diagnoseziele_100_nachweise_20261024.json')
                .read_text(encoding='utf-8'))
            goals=evidence.get('goals')
            if (evidence.get('reportVersion') == 1 and isinstance(goals,list)
                    and len(goals)==100
                    and sorted(row.get('id') for row in goals)==list(range(1,101))
                    and all(row.get('finalVerification')=='unverified' for row in goals)):
                partial_live=sum(row.get('live',{}).get('level')=='partial-operational-observation'
                                 for row in goals)
                baseline=evidence.get('liveBaseline') or {}
                ci=evidence.get('ciBaseline') or {}
                review={'status':'historical-evidence-baseline-not-feature-validation',
                    'reviewedAt':evidence.get('reviewedAt'),
                    'sourceBuild':baseline.get('build'),
                    'ciConclusionAtSourceBuild':ci.get('conclusion'),
                    'sourceCIRunId':ci.get('runId'),
                    'goalsReviewed':100,
                    'goalsWithPartialLiveObservations':partial_live,
                    'individuallyVerified':0,
                    'note':'Code file, group-level CI and sampled weekend runtime snapshots '
                           'are not individual end-to-end acceptance; the dated baseline '
                           'must not be mistaken for a test of a later build.'}
        except (OSError, ValueError, TypeError, KeyError):
            review={'status':'unavailable','reason':'evidence-matrix-missing-or-invalid'}
        return {'status':'inventory-only','total':100,'verified':6,
                'unverified':94,'counts':counts,'recordedAt':manifest.get('asOf'),
                'buildBoundAcceptance':historical_acceptance,
                'codeFilesMapped':len(unique_paths),'codeFilesPresent':present,
                'codeFilesMissing':len(unique_paths)-present,
                'codeFileScope':'existence-only-not-test-or-live-proof',
                'evidenceReview':review, 'moduleInventory':module_summary,
                'moduleDiscovery':root_discovery, 'testEvidenceInventory':test_evidence,
                'workSplit':work_split,
                'note':'Six goals have narrow dated original observations: module-root change, seven-day journal '
                       'sample, archived health comparison, Render CPU/RAM, and historic '
                       'dual-service build match plus three manually observed handset notifications. 94 remain unaccepted; no continuous '
                       'deployment, universal device delivery, causal repair or trade approval.'}
    except (KeyError, TypeError, ValueError, AttributeError, OSError):
        return {'status':'unavailable',
                'reason':'read-access-manifest-missing-or-inconsistent'}


def risk_study_brief(independent):
    """Preserve current study observations when detailed accounts exceed the cap."""
    import math
    if not isinstance(independent, dict):
        return None
    risk = independent.get('riskBudgetStudy')
    if not isinstance(risk, dict):
        return None
    allowed = {'collecting', 'descriptive-review-required', 'observed',
               'awaiting-first-live-check', 'awaiting-first-eligible-entry',
               'awaiting-first-instrumented-check', 'unavailable',
               'unavailable-optional-study-error',
               'unavailable-optional-daily-evidence-error'}
    def status(source):
        value = source.get('status')
        return value if isinstance(value, str) and value in allowed else 'unavailable'
    def numbers(source, keys):
        return {k: source[k] for k in keys if type(source.get(k)) in (int,float)
                and math.isfinite(source[k])}
    def arms(source, names, keys):
        raw = source.get('arms')
        if not isinstance(raw, list):
            return []
        out = []
        for name in names:
            matches = [a for a in raw if isinstance(a,dict) and a.get('arm') == name]
            if len(matches) == 1:
                out.append(dict(arm=name, **numbers(matches[0], keys)))
        return out
    out = dict(status=status(risk), readOnly=True, realOrders=False,
               modelOnly=True, strategyWinnerConfirmed=False,
               productProfitVerified=False, automaticPolicyChanges=False,
               scope='bounded-existing-risk-study-observations',
               **numbers(risk, ('startedAt','checkedAt')))
    out['arms'] = arms(risk, ('control3','extended5','researchOnly'),
        ('closed','wins','losses','unknown','knownNetAcrossIsolatedEpochsEur',
         'uniqueDailyCapBlocked'))
    # The loss study already records these aggregate observations. Preserve
    # them through the response cap instead of requiring the full ledger.
    # No additional data collection; absent evidence is not a zero outcome.
    loss_keys = ('startedAt','lastClosedAt','closed','totalStudyClosures',
                 'wins','losses','flat','netEur','assumedCostsEur',
                 'costTurnedGrossGainIntoLoss','observedStopRiskExceeded',
                 'lossAfterFavorableMove','excursionCoveredClosures')
    for arm in out['arms']:
        matches = [row for row in risk['arms']
                   if isinstance(row,dict) and row.get('arm') == arm['arm']]
        if len(matches) != 1 or 'lossLearning' not in matches[0]:
            continue
        loss = matches[0]['lossLearning']
        if not isinstance(loss,dict) or loss.get('status') not in (
                'descriptive-only','awaiting-instrumented-closures'):
            arm['lossLearning'] = {'status':'unavailable'}
            continue
        projected = dict(status=loss['status'], causalConclusion=False,
                         automaticPolicyChanges=False,
                         **numbers(loss,loss_keys))
        for key in ('coverageComplete','observedPricesOnly'):
            if type(loss.get(key)) is bool:
                projected[key] = loss[key]
        for field, names in (
                ('byExit', ('stop-observed','target-observed',
                            'session-end-observed','time-limit-observed',
                            'no-progress-observed','other')),
                ('byDirection', ('LONG','SHORT','other'))):
            source = loss.get(field)
            if isinstance(source,dict):
                projected[field] = {
                    name: numbers(source[name],('closed','losses','netEur'))
                    for name in names if isinstance(source.get(name),dict)}
        arm['lossLearning'] = projected
    for name, keys in (
        ('positionSizing', ('pairedClosed','unknown','startedAt')),
        ('dailyEvidence', ()),
        ('costImprovement', ('startedAt','entries','closed','unknown','pending',
            'baselineNetEur','entryFilterNetEur','profitProtectionNetEur',
            'combinedNetEur','filteredClosed','filteredBaselineNetEur',
            'filteredWins','filteredLosses','earlierProtectedExit',
            'improvedProtection','worsenedProtection'))):
        item = risk.get(name)
        if not isinstance(item,dict):
            out[name] = {'status':'unavailable'}
            continue
        part = dict(status=status(item), **numbers(item,keys))
        if name == 'positionSizing':
            part['arms'] = arms(item, ('half','threeQuarter','control'),
                ('plannedStopRiskPct','netEur','costEur','averageAllocationEur'))
        if name == 'dailyEvidence':
            current = item.get('current')
            if isinstance(current,dict):
                part['current'] = numbers(current,('firstObservedAt','lastObservedAt',
                                                    'checks','gapsOver90s'))
        out[name] = part
    return out


def focused_report(report, focus='overview'):
    """Select only fixed sanitized diagnostics; invalid focus is rejected."""
    if focus not in DIAGNOSTIC_FOCUS:
        raise ValueError('Unknown diagnostic focus')
    if not isinstance(report, dict) or focus == 'overview':
        return report
    original = report.get('areas') or {}
    areas = {name: original[name] for name in _FOCUS_AREAS[focus]
             if name in original}
    if focus == 'simulation' and 'riskStudyBrief' not in areas:
        brief = risk_study_brief(original.get('independentIntradayPaper'))
        if brief is not None:
            areas['riskStudyBrief'] = brief
    if focus == 'storage' and 'storageBrief' not in areas:
        from storage_brief import project
        areas['storageBrief'] = project(original.get('storage'))
    if focus == 'storage':
        from legacy_restore_inventory import inventory
        legacy = inventory()
        if legacy['status'] != 'unconfigured':
            areas['storageBrief'] = dict(areas.get('storageBrief') or {},
                                         legacyRestoreInventory=legacy)
    if focus in ('trades', 'signals', 'repairs'):
        sim = original.get('simulationAndPush')
        if isinstance(sim, dict):
            selected = {
                'trades': ('tradeMonitoring', 'tradeEvents', 'pushObservations'),
                'signals': ('decisionArchive',),
                'repairs': ('repairs',),
            }[focus]
            detail = sim.get('details') if isinstance(sim.get('details'), dict) else {}
            inner = detail.get('areas') if isinstance(detail.get('areas'), dict) else {}
            areas['simulationAndPush'] = {'status':sim.get('status', 'unavailable'),
                'details': {'status':detail.get('status', 'unavailable'),
                            'areas':{k:inner.get(k, {'status':'unavailable'})
                                     for k in selected}}}
            if focus == 'signals':
                areas['simulationAndPush']['signalHistory'] = sim.get(
                    'signalHistory', {'status':'unavailable'})
            if focus == 'repairs':
                journal = sim.get('history') if isinstance(sim.get('history'), dict) else {}
                areas['simulationAndPush']['history'] = {
                    'status':journal.get('status','unavailable'),
                    'journal':journal.get('journal', {'status':'unavailable'})}
        else:
            areas['simulationAndPush'] = {'status':'unavailable'}
    reduced = {key:report[key] for key in ('readOnly', 'realOrders',
        'observedAt', 'schemaVersion', 'scope') if key in report}
    # Reflect nested stale/partial/unavailable evidence in the focused
    # envelope. A top-level "observed" otherwise masks exactly the problem
    # the caller selected for diagnosis (e.g. stale 1m candles).
    finding = summary(areas)
    reduced.update(focus=focus, status='observed', areas=areas, summary=finding)
    if (not areas or finding['assessment'] == 'needs-attention'
            or any(isinstance(v,dict) and v.get('status') in
                   ('unavailable','stale','partial','degraded','failed')
                   for v in areas.values())):
        reduced['status'] = 'partial'
    # "partial" describes observation coverage, not a global outage and not
    # trading permission. Original provider timestamps are kept untouched.
    return reduced


def triage_snapshot(areas):
    """Small operator checklist from previously sanitized observations only.

    Source history is not current-feed proof; missing cases are not failed trades.
    Original source and report times are retained instead of stamping a fake fix.
    """
    areas = areas if isinstance(areas,dict) else {}
    findings=[]
    def add(code, priority, evidence_at, explanation, next_check):
        if len(findings) < 10:
            findings.append({'code':code,'priority':priority,
                             'evidenceAt':evidence_at,
                             'finding':explanation,'nextCheck':next_check,
                             'repairVerified':False,'tradeApproval':False})
    ui = (areas.get('runtime') or {}).get('marketUi') or {}
    if ui.get('codes'):
        add('MARKET_UI_RENDER_FAILURE','high',ui.get('lastObservedAt'),
            'Geöffnete Bob-Seite meldet Anzeigefehler: '+', '.join(ui['codes']),
            'DOM-Anzeige und vorhandene Kursdaten prüfen; Erholungsnachweis abwarten.')
    background = areas.get('background') or {}
    if background.get('status') not in ('ok','observed'):
        add('BACKGROUND_NOT_CONFIRMED','high',
            background.get('lastSuccessAt'), 'Hintergrundstatus nicht bestätigt.',
            'Worker-Ereignisse und letzten erfolgreichen Durchlauf vergleichen.')
    products = areas.get('products') or {}
    missing = [p.get('isin') for p in (products.get('items') or [])
               if isinstance(p,dict) and p.get('state') == 'incomplete'
               and isinstance(p.get('isin'),str)]
    if missing:
        add('PRODUCT_EVIDENCE_GAPS','high',products.get('lastCheckedAt'),
            str(len(missing))+' Produktnachweise unvollständig: '+', '.join(missing[:6])+'.',
            'Fehlende Originalquellen pro ISIN prüfen; keine Freigabe aus Schätzungen ableiten.')
    sources = (areas.get('sourceReliability') or {}).get('sources') or {}
    bad = [name for name,value in sources.items()
           if isinstance(value,dict) and value.get('state') in ('stale','failed','degraded')]
    # Source-reliability tracks every observed feed, including backups.
    # Match it to the actual source of the cached analysis bars before calling
    # a failed backup a failure of the currently selected market feed.
    active = {}
    for frame, candle in ((areas.get('market') or {}).get('candles') or {}).items():
        if not isinstance(candle,dict):
            continue
        evidence = candle.get('integrity') if isinstance(candle.get('integrity'),dict) else {}
        source = evidence.get('source') or (candle.get('last') or {}).get('source')
        if not isinstance(source,str):
            continue
        label = source.lower()
        provider = 'biquote' if 'biquote' in label else 'xaus' if 'xaus' in label else None
        if provider:
            active[str(frame)] = provider
    selected_bad, alternate_bad, unknown_bad = [], [], []
    for name in bad:
        if not isinstance(name,str) or '/' not in name:
            unknown_bad.append(name)
            continue
        provider, tf = name.split('/',1)
        selected = active.get(tf)
        if selected == provider:
            selected_bad.append(name)
        elif selected and provider in ('biquote','xaus'):
            alternate_bad.append(name)
        else:
            unknown_bad.append(name)
    if selected_bad:
        add('SOURCE_SELECTED_DEGRADED','high',None,
            str(len(selected_bad))+' aktuell gewählte Kerzenquellen mit Warnzustand: '+
            ', '.join(selected_bad[:5])+'.',
            'Originalzeit und Integrität des verwendeten Zeitfensters prüfen; keine frischen Kurse annehmen.')
    if alternate_bad:
        add('SOURCE_ALTERNATIVE_STALE','info',None,
            str(len(alternate_bad))+' alternative Kerzenquellen mit Warnzustand: '+
            ', '.join(alternate_bad[:5])+'.',
            'Verwendete Quelle getrennt prüfen; Ersatzquelle ist nicht automatisch ein aktiver Signalausfall.')
    if unknown_bad:
        add('SOURCE_HEALTH_HISTORY','review',None,
            str(len(unknown_bad))+' Quellen ohne eindeutigen Abgleich zum aktiven Datenpfad: '+
            ', '.join(unknown_bad[:5])+'.',
            'Quellenzuordnung und originale Zeitstempel prüfen; Status nicht als gesund interpretieren.')
    sim = areas.get('simulationAndPush') or {}
    if sim.get('status') == 'unavailable':
        add('SIMULATION_OBSERVATION_MISSING','review',None,
            'Simulationsdiagnose derzeit nicht lesbar.',
            'Fokus simulation prüfen; fehlende Ausgabe bedeutet nicht, dass Tests laufen.')
    else:
        # Expose bounded *recorded* event causes rather than guessing why a
        # model trade is inconclusive. These events are not trading results.
        cases = [c for a in (sim.get('accounts') or []) if isinstance(a,dict)
                 for c in ((a.get('recentCases') or {}).get('items') or [])
                 if isinstance(c,dict) and c.get('status') == 'inconclusive'
                 and (c.get('administrativeReview') or {}).get('status') != paper_case_review.STATUS]
        if cases:
            gaps = sum(any(isinstance(e,dict) and e.get('kind')=='data-gap'
                           for e in (c.get('events') or [])) for c in cases)
            deferred = sum(any(isinstance(e,dict) and e.get('kind')=='deferred-sale'
                               for e in (c.get('events') or [])) for c in cases)
            explanation = (str(len(cases))+
                ' gespeicherte Simulationsfälle ohne bestätigtes Ergebnis. '+
                str(gaps)+' mit protokollierter Datenlücke, '+
                str(deferred)+' mit verschobenem Modellverkauf.')
            add('SIMULATION_OUTCOMES_UNKNOWN','review',None, explanation,
                'Zeitgleiche Originalkurse nachweisen; nur echte Datenlücken '
                'reparieren, Modellverkauf nicht als echten Fill werten.')
    # Investigate independent source samples without equating them to inputs
    # seen by the paper worker, a product quote or a known exit.
    review = ((areas.get('simulationEvidence') or {}).get('gapReview') or {})
    counts = review.get('counts') or {}
    candidates = counts.get('reviewableInputHandoffCandidates')
    if type(candidates) is int and candidates > 0:
        add('PAPER_INPUT_HANDOFF_REVIEW','review',None,
            str(candidates)+' unterschiedliche Lückenzeitpunkte mit früher/zeitnah '
            'archiviertem Gold-API-Originalkurs, aber ohne nachgewiesene '
            'passende frische 15m-Analyse. Dies ist nur ein Prüfhinweis, '
            'keine bestätigte Ursache oder belegter Paper-Ausstieg.',
            'Die Originaluhrzeit von Kurs, Analyse und tatsächlich vom '
            'Paper-Worker empfangenem Datensatz vergleichen; einen '
            'späteren Kurs niemals rückdatieren.')
    feature = (areas.get('newFeatures') or {}).get('researchSelfReview') or {}
    if feature.get('status') == 'unavailable':
        add('RESEARCH_SELF_REVIEW_PENDING','info',feature.get('sourceReportAt'),
            'Noch kein vollständiges gespeichertes Ergebnis der neuen Forschungs-Selbstprüfung.',
            'Nächsten gespeicherten Forschungszyklus abwarten; keine Live-Regeln übernehmen.')
    return {'status':'observed','readOnly':True,
            'scope':'ranked-observations-not-automatic-repair',
            'items':findings,
            'note':'Prioritäten sind technische Sichtungsreihenfolge; keine Fehlerbehebung, Handelsfreigabe oder Renditeprognose.'}


def compact_comparison_evidence(source):
    """Retain comparison observations when detailed archives exceed the cap."""
    if not isinstance(source, dict):
        return source
    result = dict(source)
    omitted = []
    archives = source.get('gapEvidence')
    if isinstance(archives, dict):
        result['gapEvidence'] = dict(archives)
        for name in ('spotGapArchive', 'analysisGapArchive',
                     'paperInputArchive', 'paperInputLatest'):
            original = archives.get(name)
            if not isinstance(original, dict):
                continue
            entry = dict(original)
            removed = [key for key in ('items', 'profiles') if key in entry]
            for key in removed:
                entry.pop(key)
                omitted.append('gapEvidence.' + name + '.' + key)
            if removed:
                entry.update(truncated=True,
                    omittedSections=list(dict.fromkeys(
                        list(original.get('omittedSections') or []) + removed)))
            result['gapEvidence'][name] = entry
    accounts = source.get('accountSamples')
    if isinstance(accounts, list):
        result['accountSamples'] = []
        for account in accounts:
            if not isinstance(account, dict):
                result['accountSamples'].append(account)
                continue
            entry = dict(account)
            recent = account.get('recentCases')
            if isinstance(recent, dict) and isinstance(recent.get('items'), list):
                cases, removed = [], False
                for case in recent['items']:
                    if isinstance(case, dict) and 'events' in case:
                        case = dict(case)
                        case.pop('events')
                        case.update(truncated=True,
                            omittedSections=list(dict.fromkeys(
                                list(case.get('omittedSections') or []) + ['events'])))
                        removed = True
                    cases.append(case)
                if removed:
                    entry['recentCases'] = dict(recent, items=cases, truncated=True,
                        omittedSections=list(dict.fromkeys(
                            list(recent.get('omittedSections') or []) + ['items.events'])))
                    omitted.append('accountSamples.recentCases.items.events')
            result['accountSamples'].append(entry)
    if omitted:
        result.update(truncated=True, omissionReason='response-size-limit',
            omittedSections=list(dict.fromkeys(
                list(source.get('omittedSections') or []) + omitted)))
    return result


def compact_comparison_samples(source):
    """Keep bounded comparison cases and forward metrics without long case detail."""
    if not isinstance(source, dict):
        return source
    accounts = source.get('accountSamples')
    if not isinstance(accounts, list) or not all(isinstance(a, dict) for a in accounts):
        return source
    case_fields = (
        'status', 'startedAt', 'closedAt', 'lastAt', 'direction', 'modelOnly',
        'performanceEligible', 'performanceExclusionReason',
        'modelSettlementGrossPct', 'netReturnKnown', 'productReturnKnown',
        'productGrossPct', 'goldR', 'capitalMode', 'ledgerCostsDebited',
        'ledgerFeesEur', 'ledgerSlippageEur', 'ledgerModelNetEur')
    result = dict(source, accountSamples=[])
    changed = False
    for account in accounts:
        recent = account.get('recentCases')
        items = recent.get('items') if isinstance(recent, dict) else None
        if not isinstance(items, list) or not all(isinstance(c, dict) for c in items):
            result['accountSamples'].append(account)
            continue
        compact_cases = []
        removed = False
        for case in items:
            item = {k: case[k] for k in case_fields if k in case}
            for name, fields in (
                    ('evidenceChain', ('version', 'sourceAt', 'startedAt', 'complete',
                                       'performanceExcluded', 'pushLinkVerified',
                                       'brokerExecutionVerified')),
                    ('administrativeReview', ('status', 'decidedAt', 'resultVerified',
                                               'reopenOnlyWithOriginalEvidence')),
                    ('ledgerCostModel', ('version', 'feeEurPerOrder',
                                         'slippageBpsPerSide', 'extraHoldingBpsPerDay'))):
                value = case.get(name)
                if isinstance(value, dict):
                    item[name] = {k: value[k] for k in fields if k in value}
            omitted = [k for k in case if k not in item
                       and k not in ('truncated', 'omittedSections')]
            for name in ('evidenceChain', 'administrativeReview', 'ledgerCostModel'):
                if isinstance(case.get(name), dict) and isinstance(item.get(name), dict):
                    if set(case[name]) - set(item[name]):
                        omitted.append(name + '.nonessential-details')
            if omitted or case.get('truncated'):
                item.update(truncated=True, omittedSections=list(dict.fromkeys(
                    list(case.get('omittedSections') or []) + omitted)))
            removed = removed or bool(omitted)
            compact_cases.append(item)
        if removed:
            recent = dict(recent, items=compact_cases, truncated=True,
                          omittedSections=list(dict.fromkeys(
                              list(recent.get('omittedSections') or []) +
                              ['items.nonessential-details'])))
            changed = True
        result['accountSamples'].append(dict(account, recentCases=recent))
    if changed:
        result.update(truncated=True, omissionReason='response-size-limit',
                      omittedSections=list(dict.fromkeys(
                          list(source.get('omittedSections') or []) +
                          ['accountSamples.recentCases.items.nonessential-details'])))
    return result


def compact_entry_windows(source, keep=3):
    """Keep newest stored buckets and all aggregate reasons; mark view omissions."""
    if not isinstance(source, dict) or not isinstance(source.get('accounts'), list):
        return source
    rows, changed = [], False
    for account in source['accounts']:
        windows = account.get('timeWindows15m') if isinstance(account, dict) else None
        if isinstance(windows, list) and len(windows) > keep:
            # The existing projection orders newest first. Preserve that order
            # and original clocks. Do not alter source truncation or counts.
            account = dict(account, timeWindows15m=windows[:keep],
                           timeWindowsProjectionOmitted=len(windows) - keep,
                           timeWindowsProjectionReason='response-size-limit')
            changed = True
        rows.append(account)
    if not changed:
        return source
    return dict(source, accounts=rows, truncated=True,
                omittedSections=list(dict.fromkeys(
                    list(source.get('omittedSections') or []) +
                    ['accounts.timeWindows15m.nonlatest'])))



def compact_entry_latest(source):
    """Retain aggregates and newest stored block; distinguish view omissions."""
    if not isinstance(source, dict) or not isinstance(source.get('accounts'), list):
        return source
    rows, changed = [], False
    for account in source['accounts']:
        latest = account.get('latest') if isinstance(account, dict) else None
        if (isinstance(latest, list) and len(latest) > 1
                and all(isinstance(item, dict) for item in latest)
                and type(account.get('storedRecords')) is int
                and account.get('returnedRecords') == len(latest)
                and account.get('omittedRecords') == account['storedRecords'] - len(latest)
                and account['storedRecords'] >= len(latest)):
            # entry_block_evidence reads blocks[-limit:] in stored order.
            # The last returned record is the newest stored record.
            account = dict(account, latest=latest[-1:], returnedRecords=1,
                           omittedRecords=account['storedRecords'] - 1,
                           latestProjectionOmitted=len(latest) - 1,
                           latestProjectionReason='response-size-limit')
            changed = True
        rows.append(account)
    if not changed:
        return source
    return dict(source, accounts=rows, truncated=True,
                omittedSections=list(dict.fromkeys(
                    list(source.get('omittedSections') or []) +
                    ['accounts.latest.nonlatest'])))


def comparison_summary_fallback(source):
    """Last-resort bounded sample summary, not a case ledger or replay proof."""
    if not isinstance(source, dict) or source.get('status') not in ('observed', 'partial'):
        return None
    accounts = source.get('accountSamples')
    if not isinstance(accounts, list) or not all(isinstance(a, dict) for a in accounts):
        return None
    result = {k: source[k] for k in ('observedAt', 'readOnly', 'realOrders', 'scope')
              if k in source}
    result.update(status='partial', sourceStatus=source['status'],
                  truncated=True, omissionReason='response-size-limit',
                  accountSamples=[])
    omissions = list(source.get('omittedSections') or [])
    for account in accounts:
        row = {k: account[k] for k in ('profile', 'forwardValidationStatus',
                                      'forwardValidation') if k in account}
        recent = account.get('recentCases')
        if isinstance(recent, dict):
            items = recent.get('items')
            if isinstance(items, list) and all(isinstance(c, dict) for c in items):
                # Separate summary explicitly from missing per-case evidence.
                # Do not turn an unread sample into an observed empty sample.
                row['recentCases'] = {'status': 'unavailable',
                                      'sourceStatus': recent.get('status', 'unknown'),
                                      'reason': 'omitted-response-size-limit'}
                sample = {'sampleSize': len(items),
                          'scope': recent.get('scope', 'bounded-sample-only'),
                          'fullHistoryVerified': False}
                statuses = {}
                for case in items:
                    status = case.get('status')
                    key = status if status in ('open', 'closed', 'inconclusive',
                                               'pending', 'pending-exit') else 'other-or-unknown'
                    statuses[key] = statuses.get(key, 0) + 1
                sample['statusCounts'] = statuses
                for key in ('netReturnKnown', 'productReturnKnown'):
                    sample[key + 'Counts'] = {
                        'true': sum(c.get(key) is True for c in items),
                        'false': sum(c.get(key) is False for c in items),
                        'unknown': sum(type(c.get(key)) is not bool for c in items)}
                if items:
                    # Existing query is ordered by started_at DESC; this is
                    # only its first sampled case, not a new observation.
                    first = items[0]
                    sample['firstSampleClocks'] = {k: first[k] for k in
                        ('startedAt', 'closedAt', 'lastAt') if k in first}
                    chain = first.get('evidenceChain')
                    if isinstance(chain, dict) and 'sourceAt' in chain:
                        sample['firstSampleClocks']['sourceAt'] = chain['sourceAt']
                row['caseSampleSummary'] = sample
                omissions.append('accountSamples.recentCases.items')
            else:
                row['recentCases'] = {k: recent[k] for k in ('status', 'reason', 'sourceStatus')
                                      if k in recent}
        result['accountSamples'].append(row)
    archives = source.get('gapEvidence')
    if isinstance(archives, dict):
        result['gapEvidence'] = {}
        for name in ('spotGapArchive', 'analysisGapArchive', 'paperInputArchive',
                     'paperInputLatest', 'historicalReview'):
            original = archives.get(name)
            if not isinstance(original, dict):
                continue
            entry = {k: original[k] for k in (
                'status', 'readOnly', 'realOrders', 'reason', 'source', 'scope',
                'windowSeconds', 'sampledDistinctClocks', 'totalDistinctClocks',
                'sampledDistinctGapInstants', 'counts', 'observedAt', 'ageSeconds',
                'sessionMode', 'state', 'profilesObserved', 'profilesChecked',
                'profilesFreshReady', 'profilesExpected', 'archiveClockSetsMatched',
                'fullHistoricalGapCoverageVerified', 'originalTradeReplayVerified',
                'productBidVerified', 'profitOrLossVerified') if k in original}
            if 'truncated' in original:
                entry['sourceTruncated'] = original['truncated']
            dropped = [k for k in original if k not in entry and k != 'truncated']
            if dropped:
                entry.update(truncated=True, omittedSections=dropped)
                omissions.append('gapEvidence.' + name + '.details')
            result['gapEvidence'][name] = entry
    for key in ('comparisonHealth', 'entryBlockEvidence'):
        value = source.get(key)
        if isinstance(value, dict):
            result[key] = {k: value[k] for k in
                           ('status', 'sourceStatus', 'sourceArea', 'reason') if k in value}
            omissions.append(key + '.details')
    omissions.extend(k for k in source if k not in result and k != 'omittedSections')
    result['omittedSections'] = list(dict.fromkeys(omissions))
    return result


def bounded_report(report, max_bytes):
    """Omit oversized diagnostic areas explicitly, retaining small status areas."""
    import json
    def size(value):
        return len(json.dumps(value, ensure_ascii=False, separators=(',', ':'), allow_nan=False).encode('utf-8'))
    if not isinstance(report, dict) or size(report) <= max_bytes:
        return report
    result = dict(report)
    areas = dict(result.get('areas') or {})
    result.update(areas=areas, status='partial', truncated=True, omittedAreas=[])
    # Keep heartbeat, account balances, costs and evaluator observations even if
    # the optional historical journal dwarfs the entire response budget.
    simulation = areas.get('simulationAndPush')
    if isinstance(simulation, dict):
        compact = dict(simulation)
        areas['simulationAndPush'] = compact
        removed = []
        for key in ('history', 'signalHistory', 'details', 'analysis'):
            if size(result) <= max_bytes:
                break
            if key in compact:
                compact.pop(key)
                removed.append(key)
                compact.update(truncated=True, omittedSections=removed)
        # Keep account heartbeats and cost summaries even if per-trade cases
        # exceed the authorized response budget. Do not manufacture outcomes.
        if size(result) > max_bytes and isinstance(compact.get('accounts'), list):
            smaller = []
            omitted_cases = False
            for account in compact['accounts']:
                if isinstance(account, dict) and 'recentCases' in account:
                    entry = dict(account)
                    original_cases = account['recentCases']
                    source_status = (original_cases.get('status')
                                     if isinstance(original_cases, dict) else None)
                    # Preserve the source observation, not raw cases. A size
                    # omission must neither invent an outage nor clear one.
                    if source_status not in ('observed', 'unavailable', 'partial', 'failed'):
                        source_status = 'unknown'
                    entry['recentCases'] = {'status':'unavailable',
                                            'sourceStatus':source_status,
                                            'reason':'omitted-response-size-limit'}
                    smaller.append(entry)
                    omitted_cases = True
                else:
                    smaller.append(account)
            if omitted_cases:
                compact['accounts'] = smaller
                compact.update(truncated=True,
                               omittedSections=removed + ['accounts.recentCases'])
    result['summary'] = summary(areas)
    # Preserve a bounded storage core when optional full storage diagnostics
    # would otherwise displace the actual volume, warning, and one-shot result.
    # This is presentation-only: no extra SQL, archive run, push or deletion.
    brief = areas.get('storageBrief')
    if size(result) > max_bytes and isinstance(brief, dict):
        compact_brief = {key: brief[key] for key in (
            'status', 'readOnly', 'databaseBytes', 'configuredAllocationBytes',
            'budgetState', 'lastSampleAt', 'renderVolume', 'earlyWarning',
            'tailReclaimReceipt', 'largestTables')
            if key in brief}
        archive = brief.get('archive')
        if isinstance(archive, dict):
            compact_brief['archive'] = {key: archive[key] for key in (
                'latestVerifiedState', 'verifiedAt', 'recoveryKeyVerified',
                'recoveryAcceptanceState', 'deletionPermitted')
                if key in archive}
        compact_brief.update(truncated=True,
                             omittedSections=['nonessential-storage-details'])
        areas['storageBrief'] = compact_brief
    # Large optional comparisons must not displace the current virtual-account
    # balances, costs and entry-block observations.  The old largest-first
    # omission could drop simulationAndPush itself, even after its journal and
    # individual cases were removed, leaving the simulation focus unusable.
    # Preserve core evidence as long as it fits; a truly too-small response
    # still reports an explicit omission rather than pretending it was read.
    core = ('storageBrief', 'simulationAndPush', 'paperProfitEvidence',
            'simulationRuntimeBrief', 'entryBlockEvidence', 'riskStudyBrief',
            # The stored research summary is a separate compact section
            # projected from the original simulation source; never discard
            # that small proof merely because the account body is oversized.
            'strategyReport', 'intradayDailyReport')
    # A real 11-account simulation can exceed the response cap even *after*
    # dropping every optional area. Preserve a bounded, truthful account
    # projection before discarding simulationAndPush altogether. No new SQL:
    # these are only allowlisted fields from the already loaded private data.
    # Keep full account objects if they already fit, and retain the original
    # observation clock and omissions rather than re-dating evidence.
    sim = areas.get('simulationAndPush')
    accounts = sim.get('accounts') if isinstance(sim, dict) else None
    # This new reduction is exclusively for actual multi-account projections.
    # A single small account's heartbeat and nested push evaluator must not
    # lose their existing full representation just because *another* required
    # area exceeds a tiny test/view budget. Malformed/non-dict account entries
    # also cannot be truthfully projected and retain the original omission path.
    can_project_accounts = (isinstance(accounts, list) and len(accounts) >= 5
                            and all(isinstance(account, dict) for account in accounts)
                            and size(sim) > min(10_000, max_bytes // 2))
    if size(result) > max_bytes and can_project_accounts:
        account_keys = (
            'profile', 'enabled', 'status', 'checkedAt', 'startAt', 'endAt',
            'currency', 'initialCapital', 'cash', 'equity', 'dayProfit',
            'totalProfit', 'realizedProfit', 'costsDebitedEur',
            'costPeriodProfit', 'costsStartedAt', 'costsNote',
            'lastTradingEntryBlockCode', 'lastTradingEntryBlockAt', 'reason')
        compact_accounts = []
        for account in sim['accounts']:
            if not isinstance(account, dict):
                continue
            item = {key: account[key] for key in account_keys if key in account}
            for field, keys in (
                    ('recentCases', ('status', 'sourceStatus', 'reason')),
                    ('netEvidenceSample', ('status', 'brokerNetVerified')),
                    ('forwardEvidence', ('status', 'actualNetVerified', 'winnerConfirmed'))):
                source = account.get(field)
                if isinstance(source, dict):
                    item[field] = {key: source[key] for key in keys if key in source}
            compact_accounts.append(item)
        reduced = dict(sim, accounts=compact_accounts, truncated=True)
        reduced['omittedSections'] = list(dict.fromkeys(
            list(sim.get('omittedSections') or []) + ['accounts.nonessential-details']))
        areas['simulationAndPush'] = reduced
        sim = reduced
    if size(result) > max_bytes and can_project_accounts:
        # In particularly large snapshots, discard non-account subreports
        # inside this same area, but retain the original recorded status and
        # basic paper/push heartbeat. Never turn an unavailable source healthy.
        essential_sim = {key: sim[key] for key in (
            'status', 'readOnly', 'realOrders', 'accounts', 'truncated',
            'omittedSections') if key in sim}
        for key, fields_kept in (
            ('paper', ('sessionMode', 'state', 'accountsTotal', 'accountsChecked',
                       'maxCheckAgeSeconds')),
            ('push', ('activeMonitors', 'registeredSubscriptions',
                      'subscriptionState', 'deliveryStatus'))):
            value = sim.get(key)
            if isinstance(value, dict):
                essential_sim[key] = {
                    subkey: value[subkey] for subkey in fields_kept if subkey in value}
        essential_sim['truncated'] = True
        essential_sim['omittedSections'] = list(dict.fromkeys(
            list(sim.get('omittedSections') or []) + ['non-account-subreports']))
        areas['simulationAndPush'] = essential_sim

    # Reduce verbose multi-account detail before dropping entire independent
    # reports. Otherwise even tiny health/coverage proofs are lost needlessly.
    operations = areas.get('operationsSummary')
    if size(result) > max_bytes and isinstance(operations, dict):
        # The operational inventory embeds study payloads already available in
        # other focuses. Keep cases, actions, connection states and source clocks
        # before falling back to an explicit whole-area omission.
        from bob_operations import compact_snapshot
        areas['operationsSummary'] = compact_snapshot(operations)

    if size(result) > max_bytes and isinstance(areas.get('comparisonEvidence'), dict):
        areas['comparisonEvidence'] = compact_comparison_evidence(areas['comparisonEvidence'])
        comparison = areas['comparisonEvidence']
        # These exact source observations are already top-level areas in the
        # simulation focus. Do not spend the response cap on identical copies.
        for name in ('comparisonHealth', 'entryBlockEvidence'):
            original = comparison.get(name)
            if isinstance(original, dict) and original == areas.get(name):
                comparison[name] = {
                    'status': 'omitted-duplicate',
                    'sourceStatus': original.get('status', 'unknown'),
                    'sourceArea': name,
                    'reason': 'same-observation-in-separate-area'}
                comparison['truncated'] = True
                comparison['omittedSections'] = list(dict.fromkeys(
                    list(comparison.get('omittedSections') or []) + [name]))


    # The independent paper report embeds long gate/epoch histories and the
    # risk study already projected separately. Keep the actual account rows
    # and effective non-secret study policy before omitting this whole area.
    independent = areas.get('independentIntradayPaper')
    independent_accounts = (independent.get('accounts')
                            if isinstance(independent, dict) else None)
    if (size(result) > max_bytes and result.get('focus') == 'simulation'
            and isinstance(independent_accounts, list)
            and all(isinstance(row, dict) for row in independent_accounts)):
        fields = (
            'status', 'version', 'checkedAt', 'startedAt', 'readOnly',
            'realOrders', 'accountCount', 'productProfitVerified',
            'brokerFillVerified', 'strategyWinnerConfirmed',
            'missingProductQuoteAndKoProofNotWaived')
        compact_independent = {k: independent[k] for k in fields if k in independent}
        account_fields = (
            'profile', 'referenceAccount', 'label', 'initialEur',
            'accountStartedAt', 'emaPolicy', 'emaRejectedChecks',
            'closedModelBalanceEur', 'modelProfitEur',
            'markedSpotProxyEquityEur', 'entries', 'exits', 'wins', 'losses',
            'inconclusive', 'opportunities', 'opportunitiesComplete',
            'opportunitiesLowerBound', 'positionOpen', 'currentEpoch',
            'priorEpochs', 'knownClosedNetSumAcrossIndependentEpochsEur',
            'unknownPriorCapitalAtRiskEur', 'unknownPriorCapitalAtRiskComplete',
            'knownNetSumIsNotContinuousAccountReturn',
            'priorUnknownPositionOutcomesNotPriced', 'acrossEpochReturnVerified',
            'unresolvedPosition', 'lastWait', 'lastObservedAt',
            'minuteQualityGateCurrentlyFailed', 'modelOnly', 'realOrders',
            'productProfitVerified', 'brokerFillVerified')
        compact_independent['accounts'] = [
            {k: row[k] for k in account_fields if k in row}
            for row in independent_accounts]
        policy = independent.get('safetyPolicy')
        if isinstance(policy, dict):
            policy_fields = (
                'originalSpotRequired', 'quotedIssuerProductVerified',
                'actualKoGapVerified', 'paperStopRiskBudgetPct',
                'paperDayLossLimitPct', 'modelRoundTripVariableCostPct',
                'modelRoundTripFixedCostEur', 'maxHoldMinutes', 'modelOnly',
                'noOrders', 'unknownGapNotSettled',
                'perEpochRiskLimitsCannotProveContinuousAccountRiskAfterReset')
            compact_independent['safetyPolicy'] = {
                k: policy[k] for k in policy_fields if k in policy}
        # Preserve the existing, small original-input audit even when the
        # longer model histories are evicted. Never query the candles again
        # or infer an audit from account wait reasons.
        audit = independent.get('originalMinuteSourceAudit')
        if isinstance(audit, dict):
            audit_fields = (
                'status', 'checkedAt', 'validatorCode', 'reasonCodes',
                'inspectedWindowMinutes', 'distinctMinutes',
                'missingOriginalMinutes', 'checks', 'failedChecks',
                'lastFailureAt', 'lastSuccessfulAt', 'readOnly',
                'tradeRulesChanged', 'originalDataReconstructed',
                'brokerFillVerified', 'productProfitVerified')
            compact_independent['originalMinuteSourceAudit'] = {
                k: audit[k] for k in audit_fields if k in audit}
        elif 'originalMinuteSourceAudit' in independent and audit is None:
            compact_independent['originalMinuteSourceAudit'] = None
        compact_independent.update(truncated=True,
            omissionReason='response-size-limit',
            omittedSections=list(dict.fromkeys(
                list(independent.get('omittedSections') or []) +
                [k for k in independent if k not in compact_independent] +
                ['accounts.nonessential-details'])))
        if size(compact_independent) < size(independent):
            areas['independentIntradayPaper'] = compact_independent

    # The remaining comparison case details can still displace the entire
    # optional report. Retain per-profile original evidence and stored
    # forward-validation metrics before falling back to whole-area omission.
    if result.get('focus') == 'simulation' and size(result) > max_bytes:
        comparison = areas.get('comparisonEvidence')
        compact = compact_comparison_samples(comparison)
        if isinstance(compact, dict) and size(compact) < size(comparison):
            areas['comparisonEvidence'] = compact
        if size(result) > max_bytes and isinstance(areas.get('entryBlockEvidence'), dict):
            blocks = areas['entryBlockEvidence']
            compact_blocks = compact_entry_windows(blocks)
            if size(compact_blocks) < size(blocks):
                areas['entryBlockEvidence'] = compact_blocks

    # If the comparison is still too large, try a small, explicit sample
    # summary rather than discarding the entire area. Keep the full compact
    # representation when it fits. Do not evict another area for this summary.
    comparison_fallback = None
    if result.get('focus') == 'simulation' and size(result) > max_bytes:
        comparison_fallback = comparison_summary_fallback(areas.get('comparisonEvidence'))

    optional = sorted((name for name in areas if name not in core),
                      key=lambda name: size(areas[name]), reverse=True)
    for name in optional:
        if size(result) <= max_bytes:
            break
        areas[name] = {'status':'unavailable', 'reason':'omitted-response-size-limit'}
        result['omittedAreas'].append(name)

    if (comparison_fallback is not None
            and 'comparisonEvidence' in result['omittedAreas']):
        original_marker = areas['comparisonEvidence']
        areas['comparisonEvidence'] = comparison_fallback
        original_omissions = result['omittedAreas']
        original_summary = result['summary']
        result['omittedAreas'] = [name for name in original_omissions
                                  if name != 'comparisonEvidence']
        # The original summary may still repeat dozens of individual case
        # warnings from the now-omitted detailed comparison. Retain their
        # severity and count as a clearly bounded aggregate, not as cleared
        # issues; do not discard findings from any other area.
        attention = original_summary.get('attention', [])
        comparison_findings = [item for item in attention
            if item.get('area', '').startswith('comparisonEvidence.')]
        if comparison_findings:
            counts = {}
            for item in comparison_findings:
                state = item.get('state', 'unknown')
                counts[state] = counts.get(state, 0) + 1
            retained = [item for item in attention
                        if item not in comparison_findings]
            retained.insert(0, {
                'area': 'comparisonEvidence',
                'state': comparison_fallback['sourceStatus'],
                'severity': ('warning' if any(item.get('severity') == 'warning'
                                for item in comparison_findings) else 'info'),
                'meaning': 'bounded-original-comparison-findings-aggregated',
                'sampledFindingCounts': counts,
                'fullFindingCoverageVerified': False})
            result['summary'] = dict(original_summary, attention=retained)
        # The actual 15-profile weekend response still filled the cap with
        # five individual block records per profile, alongside their aggregate
        # counts and windows. Only try a smaller projection when the summary
        # otherwise cannot fit; preserve the previous projection on failure.
        original_blocks = areas.get('entryBlockEvidence')
        if size(result) > max_bytes and isinstance(original_blocks, dict):
            areas['entryBlockEvidence'] = compact_entry_latest(original_blocks)
        if size(result) > max_bytes:
            areas['comparisonEvidence'] = original_marker
            result['omittedAreas'] = original_omissions
            result['summary'] = original_summary
            if isinstance(original_blocks, dict):
                areas['entryBlockEvidence'] = original_blocks

    # Report attribution is supplemental, never more important than a
    # degraded paper heartbeat. Under a tight cap omit it explicitly first.
    heartbeat = areas.get('simulationRuntimeBrief')
    if size(result) > max_bytes and isinstance(heartbeat, dict):
        admission = heartbeat.get('reportAdmission')
        if isinstance(admission, dict):
            optional_keys = ('activeReportClass','activeReportAgeSeconds',
                'lastCapacityAt','lastCapacityWaitingClass','lastCapacityActiveClass',
                'lastCapacityActiveAgeSeconds')
            if any(key in admission for key in optional_keys):
                areas['simulationRuntimeBrief'] = dict(heartbeat,
                    reportAdmission={k:v for k,v in admission.items()
                                     if k not in optional_keys},
                    reportAttributionOmitted='response-size-limit')

    essential = sorted((name for name in areas if name in core),
                       key=lambda name: size(areas[name]), reverse=True)
    for name in essential:
        if size(result) <= max_bytes:
            break
        areas[name] = {'status':'unavailable', 'reason':'omitted-response-size-limit'}
        result['omittedAreas'].append(name)
    return result







