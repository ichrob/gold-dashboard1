"""One bounded archive run; scheduling requires separately configured runtime access.

No new service, paid scaling, source deletion, email, or trading side effects.
The ChatGPT Drive connector does not provide runtime OAuth credentials to Bob.
"""
import json
import os
from pathlib import Path
import tempfile
import time
from contextlib import contextmanager
from datetime import datetime, timezone

import evidence_archive as archive
from aiven_health import configured as aiven_restore_configured

# Folder identity is private configuration, never committed to this public repo.
FOLDER_ID = os.environ.get('BOB_ARCHIVE_DRIVE_FOLDER_ID', '')
RESERVE_BYTES = 256 * 1024 * 1024


@contextmanager
def _traffic_phase(phase, path=None, *, segments=None):
    """One bounded log per existing phase, never a second transfer or proof."""
    started = time.monotonic()
    completed = False
    try:
        yield
        completed = True
    finally:
        try:
            # A completed upload/download describes file bytes, not retries,
            # headers, billed egress or integrity verification of a download.
            size = Path(path).stat().st_size if completed and path is not None else None
            record = {
                'phase': phase, 'completed': completed, 'fileBytes': size,
                'durationMs': round((time.monotonic() - started) * 1000),
            }
            if phase in ('local-restore', 'remote-restore'):
                # Successful restore_check verified each COPY length and digest.
                # Count only outbound payload, excluding the COPY TO readback.
                sent = None
                if completed and isinstance(segments, list) and segments and all(
                    isinstance(item, dict) and type(item.get('bytes')) is int
                    and item['bytes'] >= 0 for item in segments
                ):
                    sent = sum(item['bytes'] for item in segments)
                record['logicalCopyBytesSent'] = sent
            print('BOB_ARCHIVE_TRANSFER ' + json.dumps(record, separators=(',', ':')), flush=True)
        except Exception:
            pass  # Diagnostics cannot alter the original transfer or proof.


_last_archive_quota = {}


def cached_archive_quota():
    """Last account quota from the configured archive client's existing preflight."""
    return dict(_last_archive_quota)


class GoogleDrive:
    def __init__(self, info=None, folder_id=None, parent_id=None, *, configured_archive=False):
        from google.oauth2.credentials import Credentials
        from googleapiclient.discovery import build
        # Supply through an approved secret store, never logs or repository.
        self._observe_quota = configured_archive or (info is None and folder_id is None)
        info = info if info is not None else json.loads(os.environ['BOB_ARCHIVE_GOOGLE_AUTHORIZED_USER_JSON'])
        self.folder_id = FOLDER_ID if folder_id is None else folder_id
        self.parent_id = parent_id
        credentials = Credentials.from_authorized_user_info(info)
        from google_auth_httplib2 import AuthorizedHttp
        from googleapiclient.http import build_http
        # Google's transport excludes HTTP 308 from redirects: resumable Drive
        # uploads use it as progress acknowledgement without a Location header.
        http = build_http()
        http.timeout = 30
        self.request_count = 0
        transport_request = http.request

        def counted_request(uri, *args, **kwargs):
            from urllib.parse import urlsplit
            if urlsplit(uri).hostname in ('www.googleapis.com', 'content.googleapis.com', 'drive.googleapis.com'):
                self.request_count += 1
            return transport_request(uri, *args, **kwargs)

        http.request = counted_request
        self.api = build('drive', 'v3', http=AuthorizedHttp(credentials, http=http), cache_discovery=False)

    def preflight(self, required_bytes):
        if not self.folder_id:
            raise ValueError('Private archive folder is not configured')
        folder = self.api.files().get(fileId=self.folder_id,
            fields='id,mimeType,trashed,shared,parents,capabilities(canAddChildren)').execute(num_retries=2)
        if (folder.get('trashed') or folder.get('shared') is not False or
            folder.get('mimeType') != 'application/vnd.google-apps.folder' or
            not folder.get('capabilities', {}).get('canAddChildren')):
            raise ValueError('Private writable archive folder not verified')
        if self.parent_id is not None and (not self.parent_id or folder.get('parents') != [self.parent_id]):
            raise ValueError('Archive parent placement not verified')
        observed_at = time.time()
        quota = self.api.about().get(fields='storageQuota').execute(num_retries=2)['storageQuota']
        if 'limit' not in quota or 'usage' not in quota:
            raise ValueError('Drive quota unknown; no upload permitted')
        if any(not str(quota[key]).isascii() or not str(quota[key]).isdecimal()
               for key in ('limit', 'usage')):
            raise ValueError('Invalid Drive quota')
        limit, used = int(quota['limit']), int(quota['usage'])
        if self._observe_quota:
            global _last_archive_quota
            _last_archive_quota = dict(verified=True, unit='bytes', used=used,
                                       limit=limit, observedAt=observed_at)
        available = limit - used
        if available < required_bytes + RESERVE_BYTES:
            raise ValueError('Drive reserve reached; no upgrade or deletion permitted')
        return dict(availableBytes=available, reserveBytes=RESERVE_BYTES)

    def upload(self, path, checksum, *, reserved_id=None):
        from googleapiclient.http import MediaFileUpload
        self.preflight(Path(path).stat().st_size)
        metadata = dict(name=Path(path).name, parents=[self.folder_id],
                        appProperties={'bobArchiveSha256': checksum})
        if reserved_id is not None:
            metadata['id'] = reserved_id
        request = self.api.files().create(body=metadata,
            media_body=MediaFileUpload(str(path), chunksize=4*1024*1024, resumable=True),
            fields='id,size,parents,shared,sha256Checksum')
        result = None
        while result is None:
            _, result = request.next_chunk(num_retries=2)
        if ((reserved_id is not None and result.get('id') != reserved_id) or
            result.get('shared') is not False or result.get('parents') != [self.folder_id] or
            int(result.get('size', -1)) != Path(path).stat().st_size or
            result.get('sha256Checksum') != checksum):
            raise ValueError('Uploaded metadata mismatch; no verification receipt')
        return result['id']

    def download(self, file_id, destination, max_bytes=None):
        from googleapiclient.http import MediaIoBaseDownload
        with open(destination, 'xb') as out:
            os.chmod(destination, 0o600)
            request = MediaIoBaseDownload(out, self.api.files().get_media(fileId=file_id), chunksize=4*1024*1024)
            done = False
            while not done:
                _, done = request.next_chunk(num_retries=2)
                if out.tell() > (archive.MAX_BYTES + 2*1024*1024 if max_bytes is None else max_bytes):
                    raise ValueError('Downloaded archive exceeds bounded size')


def verify_restore_isolation(source_dsn, restore_dsn):
    """Fail before export if configuration aliases the production server.

    Both probes are read-only. No credentials, hostnames or network addresses are
    returned. A separate database name alone does not isolate disk or compute.
    """
    import psycopg
    from psycopg.conninfo import conninfo_to_dict
    source = conninfo_to_dict(source_dsn)
    target = conninfo_to_dict(restore_dsn)
    if not source.get('host') or not target.get('host') or source['host'] == target['host']:
        raise ValueError('Separate restore server required')
    identities = []
    for dsn in (source_dsn, restore_dsn):
        with psycopg.connect(dsn, connect_timeout=10, options='-c statement_timeout=10000') as conn:
            conn.execute('SET TRANSACTION READ ONLY')
            row = conn.execute('SELECT inet_server_addr()::text, inet_server_port(), current_database(), pg_is_in_recovery()').fetchone()
            if not row or not row[0] or row[3]:
                raise ValueError('Writable separate restore server not verified')
            identities.append(row)
    if identities[0][0] == identities[1][0] or identities[0][2] == identities[1][2]:
        raise ValueError('Separate restore server and database required')
    return 'separate-database-instance'


def run(source_dsn, restore_dsn, work_directory, drive, *, temporary_session=False, progress=None):
    """Retain local evidence on failure; receipt exists only after remote restore.

    No schedule is installed by this function. Use an existing authorized runner
    only after real export, download and isolated restore have passed.
    """
    progress = progress or (lambda phase: None)
    progress('drive-preflight')
    root = Path(work_directory)
    root.mkdir(parents=True, exist_ok=True, mode=0o700)
    work = Path(tempfile.mkdtemp(prefix='bob-archive-', dir=root))
    now = datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')
    path = work / f'bob-evidence-{now}.zip'
    quota = drive.preflight(archive.MAX_BYTES + 2*1024*1024)
    progress('restore-isolation-check')
    isolation = verify_restore_isolation(source_dsn, restore_dsn)
    # Only a provider classification, never a hostname, address or credential.
    # Combined with the live independent-server probe, this lets future
    # receipts distinguish the active Aiven target from expiring Render tests.
    target_policy = ('aiven-uri-validated' if aiven_restore_configured({
        'DATABASE_URL': source_dsn,
        'BOB_ARCHIVE_RESTORE_DATABASE_URL': restore_dsn}) else 'other-or-unverified')
    progress('export')
    result = archive.export(source_dsn, path, progress=progress, compact_drive=True)
    zip_bytes = path.stat().st_size
    checksum = result['sha256']
    # Check locally before consuming Drive storage, then restore again from Drive.
    progress('local-restore')
    with _traffic_phase('local-restore', segments=result.get('tables')):
        archive.restore_check(path, checksum, restore_dsn, temporary_session=temporary_session)
    encrypted = os.environ.get('BOB_ARCHIVE_ENCRYPT_BEFORE_UPLOAD') == '1'
    recovery_verified = False
    if encrypted:
        # Never send the plaintext ZIP to Drive. Streaming AES-GCM uses only
        # 1-MiB chunks; its independent domain-separated key stays in process.
        import drive_archive_encryption as sealing
        progress('encrypt-before-upload')
        sealed = work / f'bob-evidence-{now}.zip.aesgcm'
        seal_proof = sealing.seal(path, sealed, checksum)
        path.unlink()
        progress('encrypted-upload')
        with _traffic_phase('drive-encrypted-upload', sealed):
            file_id = drive.upload(sealed, seal_proof['ciphertextSha256'])
        sealed.unlink()
        encrypted_download = work / 'downloaded.zip.aesgcm'
        progress('encrypted-download')
        with _traffic_phase('drive-encrypted-download', encrypted_download):
            drive.download(file_id, encrypted_download)
        progress('authenticated-decrypt')
        downloaded = work / 'downloaded.zip'
        sealing.unseal(encrypted_download, downloaded, checksum)
        # Opt-in recovery proof: the separately escrowed original root must
        # authenticate the DOWNLOADED ciphertext. Hash plaintext in memory;
        # no second plaintext ZIP or additional original deletion.
        if os.environ.get('BOB_ARCHIVE_RECOVERY_PROOF_ONCE') == '1':
            progress('verify-independent-recovery-key')
            recovery_verified = sealing.verify_recovery(
                encrypted_download, checksum)['recoveryKeyVerified']
        encrypted_download.unlink()
    else:
        # Legacy compatibility. This is not client-side encryption and cannot
        # authorize archival deletion of source diagnostic rows.
        progress('upload')
        with _traffic_phase('drive-upload', path):
            file_id = drive.upload(path, checksum)
        downloaded = work / 'downloaded.zip'
        progress('download')
        with _traffic_phase('drive-download', downloaded):
            drive.download(file_id, downloaded)
    progress('remote-restore')
    with _traffic_phase('remote-restore', segments=result.get('tables')):
        receipt = archive.restore_check(
            downloaded, checksum, restore_dsn, temporary_session=temporary_session,
            journal_witness=(encrypted and recovery_verified and
                             isolation == 'separate-database-instance' and
                             target_policy == 'aiven-uri-validated' and
                             os.environ.get('BOB_RESTORED_JOURNAL_WITNESS') == '1'))
    # Local maintenance metadata only. Never put row digests in Drive sidecars.
    hashes = receipt.pop('restoredJournalRowSha256', None)
    receipt.update(archiveZipBytes=zip_bytes, archiveZipReserveBytes=archive.MAX_BYTES-zip_bytes,
        compactSegments=result.get('compactSegments', 0), restoreIsolation=isolation, restoreTargetPolicy=target_policy,
        driveFileId=file_id, driveFolderId=getattr(drive, 'folder_id', FOLDER_ID),
        remoteDownloadVerified=True, driveQuotaBefore=quota,
        encryptionVerified=encrypted,
        encryptionVersion=sealing.FORMAT if encrypted else 'none',
        recoveryKeyVerified=recovery_verified,
        databaseBytes=result['databaseBytes'],
        storageState=__import__('storage_budget').state(result['databaseBytes']))
    if encrypted and 'bob_candle_evidence' in receipt.get('restoredResearchRows', {}):
        # Optional comparison metadata must never cost a completed backup.
        try:
            from candle_backup_witness import from_restored_backup
            receipt['candleOriginals'] = from_restored_backup(downloaded, result, receipt)
        except Exception as exc:
            receipt['candleOriginals'] = {'version':1, 'status':'unavailable',
                                          'errorType':type(exc).__name__}
        print('BOB_ARCHIVE_CANDLE_RECEIPT status='+receipt['candleOriginals']['status'], flush=True)
    receipt_path = work / f'bob-evidence-{now}-verified.json'
    receipt_path.write_text(json.dumps(receipt, sort_keys=True, indent=2))
    os.chmod(receipt_path, 0o600)
    progress('receipt-upload')
    with _traffic_phase('drive-receipt-upload', receipt_path):
        receipt_id = drive.upload(receipt_path, archive.digest(receipt_path))
    # Only redundant scratch copies after verified remote restore and receipt.
    # Database originals and the durable Drive archive remain untouched.
    downloaded.unlink()
    path.unlink(missing_ok=True)
    if hashes:
        receipt['restoredJournalRowSha256'] = hashes
    return dict(**receipt, receiptFileId=receipt_id, driveHttpRequests=getattr(drive, 'request_count', None))


if __name__ == '__main__':
    # Missing credentials fail before export. Do not print exception details that
    # could contain connection strings, OAuth content or signed upload URLs.
    try:
        result = run(os.environ['DATABASE_URL'], os.environ['BOB_ARCHIVE_RESTORE_DATABASE_URL'],
                     os.environ['BOB_ARCHIVE_WORK_DIRECTORY'], GoogleDrive())
    except Exception as error:
        print(json.dumps(dict(status='blocked-or-failed', errorType=type(error).__name__,
                              evidenceDeleted=False, deletionPermitted=False)))
        raise SystemExit(1)
    result.pop('restoredJournalRowSha256', None)
    print(json.dumps(result, sort_keys=True))
