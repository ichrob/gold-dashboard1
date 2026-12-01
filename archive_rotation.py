"""Retire one fully covered daily Drive backup after a verified weekend backup."""
from datetime import datetime, timezone
import gzip
import json
import os
from pathlib import Path
import re
import shutil
import tempfile
import zipfile
from zoneinfo import ZoneInfo

import drive_archive_encryption as sealing
import evidence_archive as archive
from archive_upload_recovery import _verified_metadata

SCOPE = 'reviewed-evidence-tables-not-full-database-backup'


def _inventory(bundle):
    files = bundle.infolist()
    if (len(files) != len(set(bundle.namelist()))
            or bundle.getinfo('manifest.json').file_size > 2*1024**2
            or sum(f.file_size for f in files) > archive.MAX_RAW_BYTES + 2*1024**2):
        raise ValueError('Invalid ZIP inventory')
    manifest = json.loads(bundle.read('manifest.json'))
    groups = {}
    if (manifest['version'] != archive.VERSION or manifest['scope'] != SCOPE
            or not manifest['tables'] or len(files) != len(manifest['tables'])+1):
        raise ValueError('Invalid archive scope')
    for i, item in enumerate(manifest['tables']):
        size = bundle.getinfo(item['file']).file_size
        columns, parts = groups.setdefault(item['name'], (item['columns'], []))
        if (item['file'] != f'{i}.copy' or size != item['bytes'] or size > archive.SEGMENT_BYTES
                or item['segment'] != len(parts) or item['columns'] != columns):
            raise ValueError('Invalid COPY segment inventory')
        parts.append(item)
    return manifest, groups


def _rows(bundle, parts):
    import hashlib
    for part in parts:
        count = 0
        digest = hashlib.sha256()
        with bundle.open(part['file']) as stream:
            while row := stream.readline(archive.MAX_ROW_BYTES+2):
                if len(row) > archive.MAX_ROW_BYTES+1 or not row.endswith(b'\n'):
                    raise ValueError('Invalid COPY row')
                digest.update(row)
                count += 1
                yield row
        if count != part['rows'] or digest.hexdigest() != part['sha256']:
            raise ValueError('COPY proof mismatch')


def covered(old_path, new_path):
    """Exact ordered subsequence implies multiset coverage, including duplicate rows.

    Reordered segments can conservatively keep an old archive. ZIPs are authenticated
    against independent receipts by the caller before this comparison.
    """
    from archive_rotation_recipe import plan
    result = plan(old_path, new_path)
    return result is not None and not result['residuals']


def _proven(proof, folder):
    return (isinstance(proof, dict) and folder and proof.get('driveFolderId') == folder
            and proof.get('version') == archive.VERSION and proof.get('scope') == SCOPE
            and proof.get('restoreTargetPolicy') == 'aiven-uri-validated'
            and proof.get('restoreIsolation') == 'separate-database-instance'
            and proof.get('encryptionVersion') == sealing.FORMAT
            and all(proof.get(k) is True for k in ('remoteDownloadVerified','restoreVerified',
                                                    'encryptionVerified','recoveryKeyVerified'))
            and proof.get('evidenceDeleted') is False and proof.get('deletionPermitted') is False
            and all(re.fullmatch(r'[A-Za-z0-9_-]{10,200}', str(proof.get(k,'')))
                    for k in ('driveFileId','receiptFileId'))
            and re.fullmatch(r'[0-9a-f]{64}', str(proof.get('archiveSha256',''))))


def _identity(drive, proof):
    file_id = proof['driveFileId']
    request = drive.api.files().get(fileId=file_id, fields=
        'id,name,parents,shared,trashed,size,sha256Checksum,appProperties,version')
    headers = {}
    request.add_response_callback(lambda response: headers.update(response))
    data = request.execute()
    size = int(data['size'])
    if (not re.fullmatch(r'bob-evidence-\d{8}T\d{6}Z\.zip\.aesgcm', data['name'])
            or not sealing.OVERHEAD < size <= archive.MAX_BYTES+sealing.OVERHEAD):
        raise ValueError('Unexpected Drive object')
    digest = _verified_metadata(data, drive, file_id, data['name'], size)
    return digest, size, data['version'], headers.get('etag')


def _single_revision(drive, file_id):
    page = drive.api.revisions().list(fileId=file_id, pageSize=2,
        fields='nextPageToken,revisions(id,keepForever)').execute()
    versions = page.get('revisions', [])
    return (not page.get('nextPageToken') and len(versions) == 1
            and versions[0].get('id') and not versions[0].get('keepForever'))


def _download(drive, proof, identity, destination):
    sealed = destination.with_suffix('.aesgcm')
    digest, size, _, _ = identity
    drive.download(proof['driveFileId'], sealed, max_bytes=size)
    if sealed.stat().st_size != size or archive.digest(sealed) != digest:
        raise ValueError('Remote object changed')
    sealing.unseal(sealed, destination, proof['archiveSha256'], recovery=True)
    sealed.unlink()


def retire(drive, old, new, record_coverage, prior=None, *, prepare_only=False):
    """Explicit prepare-only caller must hold the existing archive coordination lock.

    The scheduled caller is unchanged. Prepare one authorized replacement with
    the normal durable reservation, quota preflight and verified remote restore,
    but retain the original even if an ETag is available.
    """
    if (not _proven(old, drive.folder_id) or not _proven(new, drive.folder_id)
            or len({old['driveFileId'],new['driveFileId'],old['receiptFileId'],new['receiptFileId']}) != 4):
        return 'proof-incomplete'
    prior = prior or {}
    after = _identity(drive, new)
    try:
        before = _identity(drive, old)
    except Exception as error:
        # A crash may have followed a successful DELETE. Recover the original
        # through the published recipe before marking this idempotent retry done.
        if (getattr(getattr(error, 'resp', None),'status',None) not in (404,410)
                or not prior.get('coverageVerified')):
            raise
        from archive_rotation_restore import recover
        with tempfile.TemporaryDirectory(dir=os.environ.get('BOB_ARCHIVE_WORK_DIRECTORY','/tmp/bob-archive')) as tmp:
            recover(drive,old['driveFileId'],old['archiveSha256'],Path(tmp)/'recovery.zip')
        return 'covered-backup-removed'
    if not _single_revision(drive, old['driveFileId']):
        return 'historical-revisions-retained'
    if not before[3] and not prepare_only:
        return 'version-precondition-unavailable'
    root = os.environ.get('BOB_ARCHIVE_WORK_DIRECTORY','/tmp/bob-archive')
    with tempfile.TemporaryDirectory(dir=root) as tmp:
        path = Path(tmp)
        if shutil.disk_usage(path).free < max(2*before[1]+after[1], before[1]+2*after[1]) + 64*1024**2:
            return 'scratch-insufficient'
        _download(drive, old, before, path/'old.zip')
        _download(drive, new, after, path/'new.zip')
        import archive_rotation_recipe as recipes
        recipe = recipes.verified_recipe(path/'old.zip',old['archiveSha256'],
                                         path/'new.zip',new['archiveSha256'],path)
        if recipe is None:
            return 'unique-history-retained'
        recipe.update(baseDriveFileId=new['driveFileId'],originalDriveFileId=old['driveFileId'])
        raw = path/'recipe.json'
        raw.write_bytes(gzip.compress(json.dumps(recipe,separators=(',',':')).encode(), mtime=0))
        checksum = archive.digest(raw)
        sealed = path/('bob-covered-'+old['archiveSha256']+'-'+new['archiveSha256']+'.json.aesgcm')
        sealed_proof = sealing.seal(raw,sealed,checksum)
        if sealed_proof['ciphertextBytes'] >= before[1]:
            return 'no-storage-gain'
        from googleapiclient.errors import HttpError
        from archive_upload_recovery import _metadata
        recipe_id = prior.get('recipeDriveFileId')
        if not recipe_id:
            recipe_id = drive.api.files().generateIds(count=1,space='drive',type='files').execute()['ids'][0]
            record_coverage({'status':'recipe-reserved','recipeDriveFileId':recipe_id,
                             'replacementDriveFileId':new['driveFileId'],
                             'replacementArchiveSha256':new['archiveSha256']})
        try:
            info = _metadata(drive,recipe_id)
        except HttpError as error:
            if error.resp.status != 404:
                raise
            drive.upload(sealed,sealed_proof['ciphertextSha256'],reserved_id=recipe_id)
            info = _metadata(drive,recipe_id)
        _verified_metadata(info,drive,recipe_id,sealed.name,sealed_proof['ciphertextBytes'])
        from archive_rotation_restore import _recipe_for, _read
        packed, base_sha, base_id = _recipe_for(drive, old['archiveSha256'], old['driveFileId'], path, 0)
        if (archive.digest(packed) != checksum or base_sha != new['archiveSha256']
                or base_id != new['driveFileId']):
            raise ValueError('Recovery recipe lookup mismatch')
        recipes.restore(_read(packed), path/'new.zip', path/'reconstructed.zip')
    if _identity(drive, new) != after or _identity(drive, old) != before:
        return 'drive-version-changed'
    # Commit the substitution evidence before touching this one Drive object.
    # Proof receipts and the replacement file have distinct IDs and are retained.
    record_coverage({'status':'coverage-verified','coverageVerified':True, 'oldArchiveSha256':old['archiveSha256'],
                     'replacementArchiveSha256':new['archiveSha256'],
                     'replacementDriveFileId':new['driveFileId'], 'objectBytes':before[1],
                     'recipeDriveFileId':recipe_id, 'recipeSha256':checksum,
                     'recipeBytes':sealed_proof['ciphertextBytes']})
    if (_identity(drive, new) != after or _metadata(drive, recipe_id) != info
            or not _single_revision(drive, old['driveFileId'])):
        return 'drive-version-changed'
    if prepare_only:
        return 'replacement-prepared-original-retained'
    # The explicit preparation path must never weaken the deletion condition.
    if not before[3]:
        return 'version-precondition-unavailable'
    request = drive.api.files().delete(fileId=old['driveFileId'])
    request.headers['If-Match'] = before[3]
    request.execute(num_retries=0)
    return 'covered-backup-removed'


def after_backup(db, drive, day, attempt, new):
    if datetime.now(ZoneInfo('Europe/Zurich')).weekday() < 5 or not _proven(new, drive.folder_id):
        return
    # Called while the existing archive coordination lock is still held, after
    # the verified new receipt committed. Rotate only regular daily archives.
    if attempt != 'scheduled':
        return
    with db() as conn:
        row = conn.execute("""SELECT day,receipt->'receipt',receipt->'rotation' FROM bob_archive_attempts
            WHERE day < %s AND status='verified' AND attempt='scheduled'
            AND receipt#>>'{receipt,driveFolderId}'=%s
            AND COALESCE(receipt#>>'{rotation,status}','') <> 'covered-backup-removed'
            AND receipt#>>'{receipt,encryptionVersion}'='aes-256-gcm-stream-v1'
            AND receipt#>>'{receipt,restoreTargetPolicy}'='aiven-uri-validated'
            AND COALESCE(receipt#>>'{rotation,lastCheckedDay}','') <> %s
            ORDER BY (receipt#>>'{rotation,recipeDriveFileId}' IS NOT NULL) DESC,
                (receipt->'rotation' IS NULL) DESC, receipt#>>'{rotation,comparedWithDay}' ASC, day DESC LIMIT 1""",
            (day, drive.folder_id, day.isoformat())).fetchone()
        if not row:
            return
        info = dict(row[2] or {})
        if info.get('recipeDriveFileId'):
            saved = conn.execute("""SELECT receipt->'receipt' FROM bob_archive_attempts
                WHERE day>%s AND status='verified' AND attempt='scheduled'
                AND receipt#>>'{receipt,driveFileId}'=%s
                AND receipt#>>'{receipt,archiveSha256}'=%s LIMIT 1""",
                (row[0],info['replacementDriveFileId'],info['replacementArchiveSha256'])).fetchone()
            if not saved:
                raise ValueError('Reserved recovery base missing')
            new = saved[0]
        else:
            info['comparedWithDay'] = day.isoformat()

    def persist(fields):
        info.update(fields)
        with db() as conn:
            written = conn.execute("""UPDATE bob_archive_attempts SET receipt=jsonb_set(receipt,'{rotation}',%s::jsonb)
                WHERE day=%s AND attempt='scheduled' AND status='verified'
                AND receipt#>>'{receipt,driveFileId}'=%s""",
                (json.dumps(info), row[0], row[1]['driveFileId']))
            if written.rowcount != 1:
                raise ValueError('Historical archive claim changed')

    try:
        status = retire(drive, row[1], new, persist, info)
    except Exception as exc:
        status = 'verification-failed-' + type(exc).__name__
    persist({'status': status, 'lastCheckedDay': day.isoformat(),
             'checkedAt': datetime.now(timezone.utc).isoformat()})
    print('BOB_ARCHIVE_ROTATION '+json.dumps({'status': status,'comparedWithDay':day.isoformat()}), flush=True)
