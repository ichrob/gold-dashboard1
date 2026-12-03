"""Opt-in internal archive runner. No public endpoint, extra service or deletion."""
import json
import os
import re
import threading
import time
from datetime import datetime, timezone

_LOCK = threading.Lock()
_THREAD = None
_STATE = {'status': 'disabled', 'evidenceDeleted': False}
_REQUIRED = ('DATABASE_URL', 'BOB_ARCHIVE_DRIVE_FOLDER_ID',
             'BOB_ARCHIVE_GOOGLE_AUTHORIZED_USER_JSON', 'BOB_ARCHIVE_RESTORE_DATABASE_URL')


def readiness():
    if os.environ.get('BOB_ARCHIVE_ENABLED') != '1':
        return dict(status='disabled', evidenceDeleted=False)
    required = ('DATABASE_URL', 'BOB_ARCHIVE_PARENT_FOLDER_ID', 'BOB_ARCHIVE_RESTORE_DATABASE_URL') if os.environ.get('BOB_ARCHIVE_CREDENTIAL_SOURCE') == 'encrypted-store' else _REQUIRED
    missing = [key for key in required if not os.environ.get(key)]
    # New independent archive proofs must target the existing isolated Aiven
    # host. The expiring free Render restore test may not be used as fallback.
    if not missing:
        from aiven_health import configured as aiven_restore_configured
        if not aiven_restore_configured(os.environ):
            return dict(status='blocked', missingConfiguration=[],
                        reason='restore-target-not-aiven', evidenceDeleted=False,
                        additionalPaidServices=False)
    return dict(status='blocked' if missing else 'ready', missingConfiguration=missing,
                evidenceDeleted=False, restoreIsolation='separate-database-instance',
                additionalPaidServices=False)


def status():
    return {**readiness(), **_STATE} if _THREAD else readiness()


def metadata_db():
    """One short-lived connection, sequential with export; no shared pool wait."""
    import psycopg
    return psycopg.connect(os.environ['DATABASE_URL'], connect_timeout=10,
        application_name='bob_archive_metadata',
        options='-c statement_timeout=10000 -c lock_timeout=3000')


def init(conn):
    # Keep earlier failures/receipts intact; v3 permits one segmented attempt per day.
    conn.execute('''CREATE TABLE IF NOT EXISTS bob_archive_runs_v3 (
        day DATE PRIMARY KEY, status TEXT NOT NULL, updated_at TIMESTAMPTZ NOT NULL DEFAULT now(),
        receipt JSONB NOT NULL DEFAULT '{}'::jsonb)''')
    conn.execute('''CREATE TABLE IF NOT EXISTS bob_archive_attempts (
        day DATE NOT NULL, attempt TEXT NOT NULL, status TEXT NOT NULL,
        updated_at TIMESTAMPTZ NOT NULL DEFAULT now(), receipt JSONB NOT NULL DEFAULT '{}'::jsonb,
        PRIMARY KEY(day,attempt))''')
    # Preserve existing daily claims, including interrupted runs. A new explicit
    # operator attempt ID is required to retry today; never reset old evidence.
    conn.execute('''INSERT INTO bob_archive_attempts(day,attempt,status,updated_at,receipt)
        SELECT day,'scheduled',status,updated_at,receipt FROM bob_archive_runs_v3
        ON CONFLICT DO NOTHING''')


def cycle(db, runner=None):
    """One claim per UTC day, across processes/restarts. No ambiguous retries.

    Failed/interrupted attempts remain visible and are not automatically repeated
    that day. Claim and final receipt are tiny operational metadata, never evidence.
    """
    global _STATE
    ready = readiness()
    if ready['status'] != 'ready':
        return ready
    if not _LOCK.acquire(blocking=False):
        return dict(_STATE)
    _STATE = ready
    try:
        attempt = os.environ.get('BOB_ARCHIVE_ATTEMPT', 'scheduled')
        if not re.fullmatch(r'[A-Za-z0-9_-]{1,64}', attempt):
            _STATE = dict(status='blocked', errorType='InvalidAttemptId', evidenceDeleted=False)
            return _STATE
        # Shared PostgreSQL session lock: cold writers, ordinary VACUUM and
        # this full export cannot run simultaneously. Acquire before the daily
        # claim; a busy slot must never consume an irrevocable attempt ID.
        with db() as coordination:
            acquired = coordination.execute(
                "SELECT pg_try_advisory_lock(hashtext('bob_storage_maintenance_v1'))").fetchone()
            if acquired != (True,):
                _STATE = dict(status='busy', evidenceDeleted=False)
                return _STATE
            # End the implicit SELECT transaction while retaining the
            # session lock until this dedicated connection closes.
            if hasattr(coordination, 'commit'):
                coordination.commit()
            day = datetime.now(timezone.utc).date()
            from archive_upload_recovery import requested, verify_claim
            request = requested(os.environ.get('BOB_VERIFY_EXISTING_ARCHIVE', ''), day)
            if request is not None:
                _STATE = verify_claim(db, day, attempt, request,
                                      progress=lambda phase: _STATE.update(status='running', phase=phase))
                return _STATE
            # The session lock survives these short transactions. Commit the claim
            # before starting the export, without opening another backend.
            with coordination.transaction():
                claimed = coordination.execute('''INSERT INTO bob_archive_attempts(day,attempt,status)
                    VALUES(%s,%s,'running') ON CONFLICT DO NOTHING RETURNING day''', (day,attempt)).fetchone()
                if not claimed:
                    # We hold the cross-service lock. A prior 'running' ledger
                    # row is not a current worker or a verified archive.
                    previous = coordination.execute(
                        'SELECT status FROM bob_archive_attempts WHERE day=%s AND attempt=%s',
                        (day, attempt)).fetchone()
                    _STATE = dict(status=('claim-without-final-receipt'
                                          if previous == ('running',)
                                          else 'already-attempted-today'), evidenceDeleted=False)
            if not claimed:
                if runner is None and previous == ('verified',) and attempt == 'scheduled':
                    from zoneinfo import ZoneInfo
                    if datetime.now(ZoneInfo('Europe/Zurich')).weekday() >= 5:
                        with coordination.transaction():
                            stored = coordination.execute("""SELECT receipt->'receipt' FROM bob_archive_attempts
                                WHERE day=%s AND attempt=%s AND status='verified'""",(day,attempt)).fetchone()
                        if stored:
                            from archive_rotation import after_backup
                            from archive_runtime import drive_client
                            from drive_evidence_archive import GoogleDrive
                            drive = (drive_client(db) if os.environ.get('BOB_ARCHIVE_CREDENTIAL_SOURCE') == 'encrypted-store'
                                     else GoogleDrive())
                            after_backup(db, drive, day, attempt, stored[0])
                return _STATE
            drive = None
            try:
                if runner is None:
                    from drive_evidence_archive import run, GoogleDrive
                    def runner():
                        nonlocal drive
                        # Source is read-only; restoration requires a different server.
                        dsn = os.environ['DATABASE_URL']
                        if os.environ.get('BOB_ARCHIVE_CREDENTIAL_SOURCE') == 'encrypted-store':
                            from archive_runtime import drive_client
                            drive = drive_client(db)
                        else:
                            drive = GoogleDrive()
                        return run(dsn, os.environ['BOB_ARCHIVE_RESTORE_DATABASE_URL'], os.environ.get('BOB_ARCHIVE_WORK_DIRECTORY', '/tmp/bob-archive'),
                                   drive, progress=lambda phase: _STATE.update(status='running', phase=phase))
                result = runner()
                if not (result.get('restoreVerified') is True and
                        result.get('remoteDownloadVerified') is True and
                        result.get('deletionPermitted') is False and result.get('receiptFileId') and
                        (os.environ.get('BOB_ARCHIVE_ENCRYPT_BEFORE_UPLOAD') != '1' or
                         (result.get('encryptionVerified') is True and
                          result.get('encryptionVersion')=='aes-256-gcm-stream-v1'))):
                    raise ValueError('Verified remote receipt required')
                _STATE = dict(status='verified', receipt=result, evidenceDeleted=False)
            except Exception as error:
                # Never persist/print OAuth responses, DSNs or signed upload URLs.
                _STATE = dict(status='failed', errorType=type(error).__name__, phase=_STATE.get('phase'), evidenceDeleted=False)
            try:
                with db() as conn:
                    conn.execute('''UPDATE bob_archive_attempts SET status=%s,updated_at=now(),receipt=%s::jsonb
                        WHERE day=%s AND attempt=%s''', (_STATE['status'], json.dumps(_STATE), day, attempt))
            except Exception as error:
                # Preserve the primary export/restore error or remote success proof.
                _STATE['receiptPersistenceErrorType'] = type(error).__name__
            else:
                if drive is not None and _STATE['status'] == 'verified':
                    try:
                        from archive_rotation import after_backup
                        after_backup(db, drive, day, attempt, result)
                    except Exception as error:
                        print('BOB_ARCHIVE_ROTATION deferred '+type(error).__name__, flush=True)
            return _STATE
    finally:
        _LOCK.release()



def post_verified_weekend_reclaim(result, *, runner=None, now=None):
    """Reuse existing expressly confirmed one-shot after fresh remote restore.

    The archival coordination lock is released when cycle() returns. This
    function starts no archive and never overrides weekend, proof, provider
    volume, single-claim, or maintenance-lock gates.
    """
    if type(result) is not dict or result.get('status') != 'verified':
        return {'status': 'archive-not-verified', 'diskBytesFreed': None}
    proof = result.get('receipt')
    if (type(proof) is not dict
            or proof.get('restoreVerified') is not True
            or proof.get('remoteDownloadVerified') is not True):
        return {'status': 'restore-not-verified', 'diskBytesFreed': None}
    import storage_tail_once as tail
    if tail.configuration() is None:
        return {'status': 'not-configured', 'diskBytesFreed': None}
    if not tail._weekend(time.time() if now is None else now):
        return {'status': 'outside-weekend', 'diskBytesFreed': None}
    try:
        receipt = (tail.run_once() if runner is None else runner())
        # A compact, non-secret classification; returned receipts never carry
        # original file content, internal Drive IDs or connection details.
        approved = frozenset((
            'completed', 'deferred', 'deferred-busy', 'already-claimed',
            'backup-proof-not-fresh', 'fresh-volume-proof-unavailable',
            'memory-pressure', 'memory-proof-unavailable',
            'proof-unavailable', 'archive-running', 'failed',
            'receipt-write-failed', 'disabled', 'market-hours-deferred',
            'non-autocommit-connection'))
        status = receipt.get('status') if type(receipt) is dict else None
        return {'status': status if status in approved else 'unknown-result',
                'diskBytesFreed': None}
    except Exception:
        return {'status': 'deferred', 'diskBytesFreed': None}


def start(db):
    global _THREAD, _STATE
    if _THREAD or (readiness()['status'] != 'ready' and os.environ.get('BOB_ARCHIVE_PREPARE') != '1'):
        return
    _STATE = readiness()
    db = metadata_db
    def loop():
        # Let push/simulation startup finish. Failures never stop live workers.
        time.sleep(60)
        while True:
            try:
                if os.environ.get('BOB_ARCHIVE_PREPARE') == '1':
                    from archive_runtime import prepare
                    prepared = prepare(db)
                    _STATE.update(prepared)
                    if readiness()['status'] == 'ready' and prepared['status'] == 'prepared':
                        archive_result = cycle(db)
                        if archive_result.get('status') == 'verified':
                            followup = post_verified_weekend_reclaim(archive_result)
                            print('BOB_ARCHIVE_TAIL_FOLLOWUP ' +
                                  json.dumps(followup, sort_keys=True), flush=True)
                else:
                    archive_result = cycle(db)
                    if archive_result.get('status') == 'verified':
                        followup = post_verified_weekend_reclaim(archive_result)
                        print('BOB_ARCHIVE_TAIL_FOLLOWUP ' +
                              json.dumps(followup, sort_keys=True), flush=True)
            except Exception as error:
                _STATE.update(status='failed', errorType=type(error).__name__, evidenceDeleted=False)
            time.sleep(60 if _STATE.get('status') == 'awaiting-folder-placement' else 3600)
    _THREAD = threading.Thread(target=loop, name='bob-private-archive', daemon=True)
    _THREAD.start()
