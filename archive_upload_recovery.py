"""Finish a single interrupted, encrypted upload using the existing archive worker."""
import hashlib
import json
import os
import re
import shutil
import tempfile
import zipfile
from datetime import datetime, timezone
from pathlib import Path

import drive_archive_encryption as sealing
import evidence_archive as archive

_ID = re.compile(r'[A-Za-z0-9_-]{10,200}\Z')
_FIELDS = 'id,name,parents,shared,trashed,size,sha256Checksum,appProperties'


def requested(value, day):
    if not value:
        return None
    stamp, file_id, size = value.split('/')
    started = datetime.strptime(stamp, '%Y%m%dT%H%M%SZ').replace(tzinfo=timezone.utc)
    if (not _ID.fullmatch(file_id) or not re.fullmatch(r'[1-9][0-9]{0,9}', size)
            or not sealing.OVERHEAD < int(size) <= archive.MAX_BYTES + sealing.OVERHEAD):
        raise ValueError('Invalid single-archive recovery request')
    return (stamp, file_id, int(size), started) if started.date() == day else None


def _metadata(drive, file_id):
    return drive.api.files().get(fileId=file_id, fields=_FIELDS).execute()


def _verified_metadata(data, drive, file_id, name, size):
    digest = data.get('sha256Checksum')
    if (data.get('id') != file_id or data.get('name') != name
            or data.get('parents') != [drive.folder_id] or data.get('shared') is not False
            or data.get('trashed') is not False or str(data.get('size')) != str(size)
            or not isinstance(digest, str) or not re.fullmatch(r'[0-9a-f]{64}', digest)
            or (data.get('appProperties') or {}).get('bobArchiveSha256') != digest):
        raise ValueError('Private uploaded object verification failed')
    return digest


def _restore(drive, request, root, progress):
    from aiven_health import configured
    from drive_evidence_archive import verify_restore_isolation
    from psycopg.conninfo import conninfo_to_dict

    stamp, file_id, size, started = request
    if not configured(os.environ):
        raise ValueError('Independent Aiven restore target required')
    source = os.environ['DATABASE_URL']
    target = os.environ['BOB_ARCHIVE_RESTORE_DATABASE_URL']
    isolation = verify_restore_isolation(source, target)
    drive.preflight(64 * 1024)
    digest = _verified_metadata(_metadata(drive, file_id), drive, file_id,
                                f'bob-evidence-{stamp}.zip.aesgcm', size)
    if shutil.disk_usage(root).free < 2 * size + 2 * archive.SEGMENT_BYTES + 32 * 1024**2:
        raise ValueError('Insufficient temporary disk for bounded verification')
    sealed = root / 'input.aesgcm'
    plain = root / 'verified.zip'
    progress('encrypted-download')
    drive.download(file_id, sealed, max_bytes=size)
    if sealed.stat().st_size != size or archive.digest(sealed) != digest:
        raise ValueError('Downloaded ciphertext differs from original upload')
    progress('verify-independent-recovery-key')
    original_digest = sealing.authenticated_recovery_digest(sealed)
    progress('authenticated-decrypt')
    sealing.unseal(sealed, plain, original_digest)
    sealed.unlink()
    with zipfile.ZipFile(plain) as bundle:
        if bundle.getinfo('manifest.json').file_size > 2 * 1024**2:
            raise ValueError('Archive manifest too large')
        manifest = json.loads(bundle.read('manifest.json'))
    captured = datetime.fromisoformat(manifest['createdAt'])
    if (manifest.get('version') != archive.VERSION
            or manifest.get('sourceSchema') != 'public'
            or manifest.get('sourceDatabase') != conninfo_to_dict(source).get('dbname')
            or manifest.get('scope') != 'reviewed-evidence-tables-not-full-database-backup'
            or captured.tzinfo is None or not 0 <= (captured-started).total_seconds() <= 900):
        raise ValueError('Archive source or original time mismatch')
    progress('remote-restore')
    receipt = archive.restore_check(plain, original_digest, target)
    receipt.update(restoreIsolation=isolation, restoreTargetPolicy='aiven-uri-validated',
                   driveFileId=file_id, driveFolderId=drive.folder_id, remoteDownloadVerified=True,
                   encryptionVerified=True, encryptionVersion=sealing.FORMAT, recoveryKeyVerified=True,
                   originalSnapshotAt=captured.isoformat(), verifiedExistingUpload=True,
                   databaseBytes=manifest['databaseBytes'])
    return receipt


def _publish(drive, request, reserved, receipt, root):
    path = root / ('bob-evidence-' + request[0] + '-verified.json')
    path.write_text(json.dumps(receipt, sort_keys=True, indent=2))
    os.chmod(path, 0o600)
    digest = archive.digest(path)
    try:
        stored = _metadata(drive, reserved)
    except Exception as error:
        if getattr(getattr(error, 'resp', None), 'status', None) != 404:
            raise
        drive.upload(path, digest, reserved_id=reserved)
        stored = _metadata(drive, reserved)
    if _verified_metadata(stored, drive, reserved, path.name, path.stat().st_size) != digest:
        raise ValueError('Stored restore receipt differs from reserved content')
    # The small remote receipt must independently roundtrip, including after a restart.
    readback = root / 'receipt-readback.json'
    drive.download(reserved, readback, max_bytes=path.stat().st_size)
    if archive.digest(readback) != digest:
        raise ValueError('Receipt readback mismatch')


def verify_claim(db, day, original_attempt, request, *, progress):
    """Caller holds the regular storage session lock. Original claim stays intact."""
    stamp, file_id, size, started = request
    key = 'verify-upload-' + hashlib.sha256(file_id.encode()).hexdigest()[:32]
    with db() as conn:
        original = conn.execute('SELECT status,updated_at FROM bob_archive_attempts '
                                'WHERE day=%s AND attempt=%s', (day, original_attempt)).fetchone()
        if (not original or original[0] != 'running' or original[1].tzinfo is None
                or not -2 <= (started-original[1]).total_seconds() <= 120):
            return dict(status='blocked', errorType='OriginalClaimMismatch', evidenceDeleted=False)
        conn.execute("INSERT INTO bob_archive_attempts(day,attempt,status) VALUES(%s,%s,'running') "
                     "ON CONFLICT DO NOTHING", (day, key))
        status, state = conn.execute('SELECT status,receipt FROM bob_archive_attempts '
                                     'WHERE day=%s AND attempt=%s FOR UPDATE', (day, key)).fetchone()
        if status in ('verified-existing-upload', 'verified'):
            return dict(status='already-attempted-today', evidenceDeleted=False)
        count = state.get('recoveryAttempts', 0)
        if type(count) is not int or not 0 <= count < 3:
            return dict(status='blocked', errorType='RecoveryAttemptLimit', evidenceDeleted=False)
        state = dict(state, recoveryAttempts=count + 1)
        _save(conn, day, key, 'running', state, count)
    try:
        if os.environ.get('BOB_ARCHIVE_CREDENTIAL_SOURCE') == 'encrypted-store':
            from archive_runtime import drive_client
            drive = drive_client(db)
        else:
            from drive_evidence_archive import GoogleDrive
            drive = GoogleDrive()
        work = Path(os.environ.get('BOB_ARCHIVE_WORK_DIRECTORY', '/tmp/bob-archive'))
        work.mkdir(parents=True, mode=0o700, exist_ok=True)
        with tempfile.TemporaryDirectory(dir=work) as directory:
            root = Path(directory)
            if 'pendingReceipt' not in state:
                receipt = _restore(drive, request, root, progress)
                reserved = drive.api.files().generateIds(count=1, space='drive', type='files').execute()['ids'][0]
                if not _ID.fullmatch(reserved):
                    raise ValueError('Receipt ID unavailable')
                state.update(pendingReceipt=receipt, reservedReceiptId=reserved)
                with db() as conn:
                    _save(conn, day, key, 'running', state, count + 1)
            progress('receipt-upload')
            _publish(drive, request, state['reservedReceiptId'], state['pendingReceipt'], root)
        # Existing 'verified' rows can enable legacy maintenance. This isolated
        # verification is evidence only and must never authorize compaction.
        result = dict(status='verified-existing-upload', evidenceDeleted=False,
                      receipt=dict(state['pendingReceipt'], receiptFileId=state['reservedReceiptId']))
        with db() as conn:
            _save(conn, day, key, 'verified-existing-upload', result, count + 1)
        return result
    except Exception as error:
        # Keep the reserved ID and exact receipt for repeatable publication.
        state.update(errorType=type(error).__name__, evidenceDeleted=False)
        with db() as conn:
            _save(conn, day, key, 'failed', state, count + 1)
        return dict(status='failed', errorType=type(error).__name__, evidenceDeleted=False)


def _save(conn, day, key, status, state, expected_count):
    # A lost session lock must not allow a previous worker to overwrite a
    # newer reservation or publish a different Drive receipt for the same claim.
    saved = conn.execute('UPDATE bob_archive_attempts SET status=%s,updated_at=now(),receipt=%s::jsonb '
                         "WHERE day=%s AND attempt=%s AND status IN ('running','failed') "
                         "AND coalesce((receipt->>'recoveryAttempts')::int,0)=%s",
                         (status, json.dumps(state), day, key, expected_count))
    if saved.rowcount != 1:
        raise RuntimeError('Stale recovery attempt')
