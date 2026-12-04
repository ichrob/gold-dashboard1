"""Bounded storage observations for durable comparison evidence.

No research deletion, downsampling, paid scaling or order side effects.
Database size excludes WAL and other databases; never label it disk free space.
"""
import json
import threading
import time
from contextlib import nullcontext
from datetime import datetime
from zoneinfo import ZoneInfo

# Confirmed production capacity; logical-size warnings remain distinct from disk use.
from storage_capacity import ALLOCATION_BYTES, CAUTION_BYTES, ACTION_BYTES
_NEXT=0
_LOCK=threading.Lock()
_SAMPLE_SLOT_SECONDS=1800
_REPORT_SAMPLE_LIMIT=336
_REPORT_ZURICH=ZoneInfo('Europe/Zurich')


def _report_sample_slots(available):
    """Choose only the fixed report endpoints from the bounded slot index.

    The old report detoasted all five JSON columns for 336 rows even though its
    projections use only the newest/oldest row, short-window bands, fixed daily
    endpoints and Zurich trade-window endpoints.  Read the small primary-key
    index first, then fetch full JSON only for the rows that can affect output.
    """
    slots=sorted({row[0] if isinstance(row,(tuple,list)) and row else row
                  for row in available
                  if type(row[0] if isinstance(row,(tuple,list)) and row else row) is int},
                 reverse=True)[:_REPORT_SAMPLE_LIMIT]
    if not slots:return []
    latest,oldest=slots[0],slots[-1]
    selected={latest,oldest}
    # Exact tolerance bands consumed by storage_forensics.recent_windows/daily.
    for slot in slots:
        age=latest-slot
        if (90*60<=age<=150*60 or 330*60<=age<=390*60
                or 23*3600<=age<=25*3600):
            selected.add(slot)
    available_set=set(slots)
    # Exact 18:00 UTC endpoints consumed by storage_daily_compact.
    fixed_end=((latest-18*3600)//86400)*86400+18*3600
    for day in range(8):
        slot=fixed_end-day*86400
        if slot in available_set:selected.add(slot)
    # Preserve each observed Zurich date plus its exact 08:00/22:00 endpoints.
    # The per-day sentinel keeps a missing-both-endpoints day visible as missing.
    by_day={}
    for slot in slots:
        day=datetime.fromtimestamp(slot,_REPORT_ZURICH).date()
        by_day.setdefault(day,slot)
    for day,sentinel in by_day.items():
        selected.add(sentinel)
        for hour in (8,22):
            endpoint=int(datetime(day.year,day.month,day.day,hour,
                                  tzinfo=_REPORT_ZURICH).timestamp())
            if endpoint in available_set:selected.add(endpoint)
    return sorted(selected,reverse=True)


def _load_report_samples(conn):
    if __import__('operational_journal').enabled():
        import capacity_history
        available=capacity_history.query('slots')
        if len(available)>=_REPORT_SAMPLE_LIMIT:
            return capacity_history.rows(_report_sample_slots(available))
        legacy=conn.execute('SELECT slot FROM bob_storage_samples ORDER BY slot DESC LIMIT 336').fetchall()
        slots=_report_sample_slots(available+[r[0] for r in legacy])
        remote=set(available)
        local=[slot for slot in slots if slot not in remote]
        rows=capacity_history.rows([slot for slot in slots if slot in remote])
        if local:
            rows+=conn.execute('SELECT slot,database_bytes,relation_bytes,writer_stats,entry_exit_metrics,sampled_at FROM bob_storage_samples WHERE slot=ANY(%s::bigint[])',(local,)).fetchall()
        return sorted(rows,key=lambda r:r[0],reverse=True)
    # The first query is index-only and contains no JSON/TOAST payload.
    available=conn.execute('''SELECT slot FROM bob_storage_samples
        ORDER BY slot DESC LIMIT 336''').fetchall()
    slots=_report_sample_slots(available)
    if not slots:return []
    return conn.execute('''SELECT slot,database_bytes,relation_bytes,writer_stats,
        entry_exit_metrics,sampled_at FROM bob_storage_samples
        WHERE slot=ANY(%s::bigint[]) ORDER BY slot DESC''',(slots,)).fetchall()


def init(conn):
    # PostgreSQL ALTER TABLE ... ADD COLUMN IF NOT EXISTS still requests an
    # AccessExclusiveLock, even when the column already exists. This formerly
    # ran during every server startup; a real 2026-11-13 rollout deadlocked
    # against the optional storage-layout size reader on this table. Read the
    # catalog first and issue DDL only for a genuinely missing installation.
    # First-install IF NOT EXISTS keeps the existing concurrent-install guard.
    table = conn.execute("SELECT to_regclass('bob_storage_samples')").fetchone()
    if not table or table[0] is None:
        conn.execute('''CREATE TABLE IF NOT EXISTS bob_storage_samples (
            slot BIGINT PRIMARY KEY, sampled_at TIMESTAMPTZ NOT NULL DEFAULT now(),
            database_bytes BIGINT NOT NULL,
            relation_bytes JSONB NOT NULL DEFAULT '{}'::jsonb,
            writer_stats JSONB NOT NULL DEFAULT '{}'::jsonb)''')
    columns = (
        'relation_bytes', 'writer_stats', 'entry_exit_metrics',
    )
    present = {name for (name,) in conn.execute(
        """SELECT attname FROM pg_attribute
           WHERE attrelid=to_regclass('bob_storage_samples')
             AND attnum>0 AND NOT attisdropped
             AND attname=ANY(%s::text[])""", (list(columns),)
    ).fetchall()}
    for name in columns:
        if name not in present:
            # Names are the fixed local allowlist, never request values.
            conn.execute(
                "ALTER TABLE bob_storage_samples ADD COLUMN IF NOT EXISTS "
                + name + " JSONB NOT NULL DEFAULT '{}'::jsonb")
    # Tiny derived daily snapshots for five areas; no evidence or source deletion.
    __import__('storage_knowledge').init(conn)
    __import__('storage_case_results').init(conn)
    __import__('storage_history_evaluations').init(conn)
    __import__('storage_paper_evaluation').init(conn)
    __import__('storage_quality_evaluation').init(conn)
    __import__('storage_improvement_evaluation').init(conn)


def state(size):
    return 'action-required' if size>=ACTION_BYTES else 'caution' if size>=CAUTION_BYTES else 'below-budget-threshold'


def maybe_observe(conn,now=None):
    global _NEXT
    now=time.time() if now is None else now
    if now<_NEXT or not _LOCK.acquire(blocking=False):return
    try:
        _NEXT=now+1800
        slot=int(now//_SAMPLE_SLOT_SECONDS)*_SAMPLE_SLOT_SECONDS
        # SAVEPOINT protects the diagnostic event if metadata maintenance is unavailable.
        with conn.transaction():
            conn.execute("SET LOCAL statement_timeout='3s'")
            # A process-local timer resets at every deploy. Serialize the
            # expensive catalog/summary work across instances and check the
            # durable half-hour slot before scanning any source tables.
            acquired=conn.execute(
                "SELECT pg_try_advisory_xact_lock(hashtext('bob_storage_sample_v1'))"
            ).fetchone()
            if acquired != (True,):
                _NEXT=now+60
                return
            if not __import__('operational_journal').enabled() and conn.execute(
                    'SELECT 1 FROM bob_storage_samples WHERE slot=%s',(slot,)).fetchone():
                _NEXT=slot+_SAMPLE_SLOT_SECONDS
                return
            size=conn.execute('SELECT pg_database_size(current_database())').fetchone()[0]
            relations=conn.execute('''SELECT relname,pg_total_relation_size(relid)
                FROM pg_stat_user_tables WHERE schemaname=current_schema()''').fetchall()
            relation_bytes={name:value for name,value in relations
                if isinstance(name,str) and isinstance(value,int) and value>=0}
            counters=__import__('storage_forensics').snapshot_counters(conn)
            try:
                # Nested transaction/savepoint keeps an optional aggregate
                # timeout from aborting the core capacity observation.
                with conn.transaction():
                    entry_exit=__import__('entry_exit_storage').sample(conn)
            except Exception:
                # Never lose the core capacity sample when the optional fixed
                # comparison aggregate is temporarily unavailable.
                entry_exit={}
            if __import__('operational_journal').enabled():
                import capacity_history
                at=datetime.fromtimestamp(now,_REPORT_ZURICH)
                packet=capacity_history.encode((slot,size,relation_bytes,counters,entry_exit,at))
                if capacity_history.query('put',rows=[packet]) is not True:
                    raise OSError('Capacity write unconfirmed')
            else:
                conn.execute('''INSERT INTO bob_storage_samples(slot,database_bytes,relation_bytes,writer_stats,entry_exit_metrics)
                    VALUES(%s,%s,%s::jsonb,%s::jsonb,%s::jsonb) ON CONFLICT DO NOTHING''',
                    (slot,size,json.dumps(relation_bytes,sort_keys=True),
                     json.dumps(counters,sort_keys=True),json.dumps(entry_exit,sort_keys=True)))
                # Only capacity telemetry expires. Never delete test/market evidence.
                conn.execute('DELETE FROM bob_storage_samples WHERE slot<%s',(int(now)-90*86400,))
        # Separate bounded savepoints: failed/slow summaries never undo telemetry,
        # block diagnostic delivery, or alter original market/test evidence.
        try:
            __import__('storage_knowledge').capture(conn, now)
        except Exception:
            pass
    except Exception:
        _NEXT=now+300
    finally:
        _LOCK.release()


def _sanitized_archive_attempt(row):
    """Never expose Drive file identifiers, auth metadata or original receipts."""
    if not row:
        return None
    stored = row[2] if isinstance(row[2], dict) else {}
    proof = stored.get('receipt') if isinstance(stored.get('receipt'), dict) else {}
    return {'status': row[0], 'updatedAt': str(row[1]),
            'phase': stored.get('phase'), 'errorType': stored.get('errorType'),
            'receiptPersistenceErrorType': stored.get('receiptPersistenceErrorType'),
            'encryptionVerified': proof.get('encryptionVerified') is True,
            'encryptionVersion': (proof.get('encryptionVersion') if
                                  proof.get('encryptionVersion') in
                                  ('none','aes-256-gcm-stream-v1') else None),
            'restoreTargetPolicy': (proof.get('restoreTargetPolicy') if
                                    proof.get('restoreTargetPolicy') in
                                    ('aiven-uri-validated', 'other-or-unverified') else None),
            'restoreVerified': proof.get('restoreVerified') is True,
            'remoteDownloadVerified': proof.get('remoteDownloadVerified') is True,
            'originalSnapshotAt': proof.get('originalSnapshotAt')
                if row[0] == 'verified-existing-upload' else None,
            'recoveryKeyVerified': proof.get('recoveryKeyVerified') is True,
            # Only a numeric quota snapshot from the *verified* archive receipt.
            # This is historical Google Drive availability, never current quota.
            'driveQuotaAvailableAtArchive': (
                proof.get('driveQuotaBefore', {}).get('availableBytes')
                if isinstance(proof.get('driveQuotaBefore'), dict)
                and type(proof['driveQuotaBefore'].get('availableBytes')) is int
                and 0 <= proof['driveQuotaBefore']['availableBytes'] <= 10**13
                else None),
            'driveHttpRequests': (proof.get('driveHttpRequests') if
                type(proof.get('driveHttpRequests')) is int and 0 <= proof['driveHttpRequests'] <= 10**7 else None),
            'restoreIsolation': (proof.get('restoreIsolation') if
                                 proof.get('restoreIsolation') ==
                                 'separate-database-instance' else None),
            'scope': (proof.get('scope') if proof.get('scope') ==
                      'reviewed-evidence-tables-not-full-database-backup' else None),
            'deletionPermitted': proof.get('deletionPermitted'),
            'evidenceDeleted': stored.get('evidenceDeleted') is True}


def archive_status(conn):
    """Show latest claim and last verified restore separately, including rollouts.

    Interrupted attempts must remain visible but must not hide an earlier
    verified original or turn that old receipt into fresh permission. No retry,
    ledger mutation, token exposure or external archive read is performed.
    """
    process = __import__('archive_worker').status()
    aiven = __import__('aiven_health').status()
    if aiven['enabled']:
        process = {**process, 'aivenHealth': aiven}
    try:
        with conn.transaction() if hasattr(conn, 'transaction') else nullcontext():
            latest = conn.execute('''SELECT status,updated_at,receipt FROM bob_archive_attempts
                ORDER BY updated_at DESC LIMIT 1''').fetchone()
            verified = latest
            if latest and latest[0] != 'verified':
                verified = conn.execute('''SELECT status,updated_at,receipt FROM bob_archive_attempts
                    WHERE status='verified' ORDER BY updated_at DESC LIMIT 1''').fetchone()
    except Exception:
        return process
    if not latest:
        return process
    output = {**process,
              'latestPersistedAttempt':_sanitized_archive_attempt(latest)}
    if verified:
        output['latestVerifiedAttempt'] = _sanitized_archive_attempt(verified)
    try:
        from archive_capacity import quota_history
        with conn.transaction() if hasattr(conn, 'transaction') else nullcontext():
            output['driveForecast'] = quota_history(conn)
    except Exception:
        output['driveForecast'] = {'state': 'unavailable'}
    try:
        with conn.transaction() if hasattr(conn, 'transaction') else nullcontext():
            row = conn.execute("""SELECT receipt#>>'{rotation,status}', receipt#>>'{rotation,checkedAt}'
                FROM bob_archive_attempts WHERE receipt#>>'{rotation,checkedAt}' IS NOT NULL
                ORDER BY receipt#>>'{rotation,checkedAt}' DESC LIMIT 1""").fetchone()
        if row:
            state = row[0]
            allowed = ('covered-backup-removed','unique-history-retained','no-storage-gain',
                       'historical-revisions-retained','version-precondition-unavailable',
                       'drive-version-changed','proof-incomplete','scratch-insufficient')
            output['rotationState'] = state if state in allowed else 'verification-incomplete'
    except Exception:
        pass
    if latest[0] == 'running':
        # An old 'running' claim can mean a rolling service deploy interrupted
        # the process. Only mark it as a *review candidate*, not a proven error.
        from datetime import datetime, timezone
        try:
            age = (datetime.now(timezone.utc) - datetime.fromisoformat(
                str(latest[1]).replace('Z','+00:00'))).total_seconds()
        except (ValueError, TypeError, OverflowError):
            age = None
        output['incompleteClaimReview'] = (
            'nonterminal-overdue' if age is not None and age > 600 else
            'running-or-recent' if age is not None else 'unknown')
    return output


def report(conn,now=None):
    now=time.time() if now is None else now
    size=conn.execute('SELECT pg_database_size(current_database())').fetchone()[0]
    # Catalog statistics and size functions, never full COUNT(*) scans of evidence.
    tables=conn.execute('''SELECT relname,pg_total_relation_size(relid),
        n_live_tup,n_dead_tup,last_autovacuum
        FROM pg_stat_user_tables WHERE schemaname=current_schema()
        ORDER BY pg_total_relation_size(relid) DESC LIMIT 12''').fetchall()
    samples=_load_report_samples(conn)
    growth=None;days=None
    if len(samples)>1:
        last,first=samples[0],samples[-1]
        elapsed=last[0]-first[0]
        if elapsed>=86400:
            growth=(last[1]-first[1])*86400/elapsed
            if growth>0:days=max(0,(ACTION_BYTES-size)/growth)
    relation_samples=[sample for sample in samples
        if isinstance(sample[2],dict) and sample[2]]
    relation_deltas=[]
    relation_elapsed=None
    relation_first_at=None
    relation_last_at=None
    if len(relation_samples)>1:
        latest,baseline=relation_samples[0],relation_samples[-1]
        relation_last_at,relation_first_at=latest[0],baseline[0]
        relation_elapsed=relation_last_at-relation_first_at
        if relation_elapsed>0:
            names=set(latest[2])|set(baseline[2])
            for name in names:
                before=baseline[2].get(name)
                after=latest[2].get(name)
                if isinstance(before,int) and isinstance(after,int):
                    relation_deltas.append(dict(table=name,bytesBefore=before,
                        bytesAfter=after,bytesDelta=after-before))
            relation_deltas.sort(key=lambda item:(abs(item['bytesDelta']),item['table']),reverse=True)
    persisted_archive = archive_status(conn)
    image_module = __import__('android_image_backup_readiness')
    image_backup_readiness = image_module.report()
    # Boolean only: this SELECT never reads/returns PNGs, app text, ISINs,
    # token hashes or batch IDs, and cannot authorize an actual backup.
    image_backup_readiness['syncedSourceBatchCandidatePresent'] = (
        image_module.synced_source_candidate_present(conn))
    decision_preview = __import__('cold_decision_product_writer').preview(
        conn, now=now, archive_proof=persisted_archive)
    return dict(status='observed',readOnly=True,observedAt=now,
        databaseDiagnostics=__import__('database_diagnostics').report(conn),
        databaseBytes=size,configuredAllocationBytes=ALLOCATION_BYTES,
        budgetState=state(size),cautionBytes=CAUTION_BYTES,actionBytes=ACTION_BYTES,
        scope='logical-database-size-not-total-disk-use-or-free-space',
        estimatedGrowthBytesPerDay=round(growth) if growth is not None else None,
        estimatedDaysToActionThreshold=round(days,1) if days is not None else None,
        growthStatus='observed' if growth is not None else 'needs-at-least-24-hours',
        lastSampleAt=samples[0][0] if samples else None,
        relationGrowthStatus='observed' if relation_deltas else 'needs-two-fixed-snapshots',
        relationBaselineSampleAt=relation_first_at,
        relationLatestSampleAt=relation_last_at,
        relationElapsedSeconds=relation_elapsed,
        largestTableDeltas=relation_deltas[:12],
        featureAllocation=__import__('feature_storage').report(samples, now),
        categoryInventory=__import__('storage_category_inventory').report(samples, tables),
        storageForensics=__import__('storage_forensics').report(conn,samples),
        fixedSlotDaily=__import__('storage_daily_compact').report(samples),
        entryExitStorage=__import__('entry_exit_storage').report(conn,samples,now),
        androidImageDuplication=__import__('android_image_storage_audit').report(conn),
        androidImageAgeReview=__import__('android_image_age_review').report(conn),
        androidImageReferenceShadow=__import__('android_image_reference_shadow').report(conn),
        androidImageBackupReadiness=image_backup_readiness,
        largestTables=[dict(table=name,bytes=n,estimatedRows=live,estimatedDeadRows=dead,
            lastAutovacuum=str(vac) if vac else None) for name,n,live,dead,vac in tables],
        archiveWorker={**persisted_archive, 'originalImageBackupReadiness': image_backup_readiness},
        tailReclaimReceipt=__import__('storage_tail_once').receipt_status(conn),
        decisionProductsPreview=decision_preview,
        decisionProductsPilot=__import__('decision_product_pilot').status(conn),
        coldMetrics=__import__('cold_metrics').status(conn),
        layout=__import__('storage_layout').report(conn),
        knowledgeSummaries=__import__('storage_knowledge').report(conn),
        paperFinalReceipts=__import__('storage_case_results').report(conn),
        historyEvaluations=__import__('storage_history_evaluations').report(conn),
        paperDailyEvaluations=__import__('storage_paper_evaluation').report(conn),
        qualityEvaluations=__import__('storage_quality_evaluation').report(conn),
        improvementEvaluations=__import__('storage_improvement_evaluation').report(conn),
        renderVolume=__import__('render_disk_metrics').report(),
        renderMemorySample=__import__('render_memory_guard').cached_memory(),
        archiveDriveQuotaSample=__import__('drive_evidence_archive').cached_archive_quota(),
        coldAnalysis=__import__('cold_analysis').status(conn),
        coldTests=__import__('cold_test_evidence').status(conn),
        coldObservations=__import__('cold_observations').status(conn),
        offloadPolicy=__import__('storage_pressure').policy(size),
        evidenceDeleted=False,automaticPaidScaling=False,
        note='Cold metric payloads retain their keys and verified private archive references. '
             'Dead-row estimates do not measure reclaimable disk bytes. Capacity forecasts are estimates.')
