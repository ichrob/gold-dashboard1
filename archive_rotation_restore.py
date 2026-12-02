"""Recover a retired daily ZIP using its original receipt and Bob's recovery key."""
import argparse
import gzip
import json
import os
from pathlib import Path
import re
import tempfile

import archive_rotation_recipe as recipes
import drive_archive_encryption as sealing
import evidence_archive as archive
from archive_upload_recovery import _metadata, _verified_metadata


def _recipe_for(drive, old_sha, old_id, work, index, *, forbidden_ids=()):
    prefix = 'bob-covered-'+old_sha+'-'
    if not re.fullmatch('[A-Za-z0-9_-]{10,200}',drive.folder_id):
        raise ValueError('Invalid private folder')
    reply = drive.api.files().list(q=f"'{drive.folder_id}' in parents and trashed=false and name contains '{prefix}'",
                                   fields='incompleteSearch,nextPageToken,files(id,name)',pageSize=2).execute()
    matches = reply.get('files',[])
    if reply.get('incompleteSearch') or reply.get('nextPageToken') or len(matches) != 1:
        raise ValueError('Unique recovery recipe required')
    found = matches[0]
    if found.get('id') == old_id or found.get('id') in forbidden_ids:
        raise ValueError('Recovery recipe aliases an original archive')
    data = _metadata(drive,found['id'])
    name = data['name']
    if not re.fullmatch(prefix+r'[0-9a-f]{64}\.json\.aesgcm',name):
        raise ValueError('Unexpected recovery recipe name')
    size = int(data['size'])
    if not sealing.OVERHEAD < size <= recipes.MAX_RECIPE+sealing.OVERHEAD:
        raise ValueError('Oversized recovery recipe')
    digest = _verified_metadata(data,drive,found['id'],name,size)
    sealed = work/'recipe.aesgcm'
    packed = work/f'recipe-{index}.gz'
    drive.download(found['id'],sealed,max_bytes=size)
    if archive.digest(sealed) != digest:
        raise ValueError('Recovery recipe upload mismatch')
    sealing.unseal(sealed,packed,sealing.authenticated_recovery_digest(sealed),recovery=True)
    sealed.unlink()
    recipe = _read(packed)
    if (recipe['originalSha256'] != old_sha or recipe['originalDriveFileId'] != old_id or
            name != prefix+recipe['baseSha256']+'.json.aesgcm'):
        raise ValueError('Recovery recipe binding mismatch')
    return packed,recipe['baseSha256'],recipe['baseDriveFileId']


def _read(path):
    with gzip.open(path,'rb') as stream:
        raw=stream.read(recipes.MAX_RECIPE+1)
    if len(raw)>recipes.MAX_RECIPE:
        raise ValueError('Oversized recovery recipe')
    return json.loads(raw)


def _recipe_inventory(drive):
    """List all direct children; reject partial results, aliases and subfolders."""
    if not re.fullmatch('[A-Za-z0-9_-]{10,200}', drive.folder_id):
        raise ValueError('Invalid private folder')
    found, seen, tokens = {}, set(), set()
    token = None
    for _ in range(100):
        args = dict(q=f"'{drive.folder_id}' in parents and trashed=false",
                    fields='incompleteSearch,nextPageToken,files(id,name,mimeType,version)',
                    pageSize=1000)
        if token:
            args['pageToken'] = token
        reply = drive.api.files().list(**args).execute()
        if reply.get('incompleteSearch') or not isinstance(reply.get('files'), list):
            raise ValueError('Incomplete recipe inventory')
        for item in reply['files']:
            key, name = item.get('id'), item.get('name')
            if (not isinstance(key, str) or not re.fullmatch('[A-Za-z0-9_-]{10,200}', key)
                    or key in seen or not isinstance(name, str)
                    or not item.get('mimeType')
                    or item['mimeType'] in ('application/vnd.google-apps.folder',
                                             'application/vnd.google-apps.shortcut')):
                raise ValueError('Ambiguous archive inventory')
            seen.add(key)
            if name.startswith(('bob-covered-', 'bob-legacy-covered-')):
                if not str(item.get('version', '')).isdigit():
                    raise ValueError('Missing recipe object version')
                found[key] = (name, str(item['version']))
                if len(found) > 1000:
                    raise ValueError('Recipe inventory exceeds bounded budget')
        token = reply.get('nextPageToken')
        if not token:
            return found
        if token in tokens:
            raise ValueError('Repeated inventory page')
        tokens.add(token)
    raise ValueError('Incomplete inventory page budget')


def incoming_recipe_references(drive, file_id, checksum, *, work_directory):
    """Read-only direct-folder dependency audit, not a deletion permission.

    The caller must hold the archive lock and independently establish that this
    folder covers every recipe writer and durable reservation. An empty result
    alone is never a complete authorization. Fail on changed or unknown recipes.
    """
    from archive_legacy_rotation import _pair

    if (not re.fullmatch('[A-Za-z0-9_-]{10,200}', file_id)
            or not re.fullmatch('[0-9a-f]{64}', checksum)):
        raise ValueError('Invalid candidate identity')
    inventory = _recipe_inventory(drive)
    incoming = []
    for key, (name, version) in inventory.items():
        match = re.fullmatch(r'bob-(legacy-)?covered-([0-9a-f]{64})-([0-9a-f]{64})\.json\.aesgcm', name)
        if not match:
            raise ValueError('Unknown recovery recipe name')
        def metadata():
            return drive.api.files().get(fileId=key, fields=
                'id,name,parents,shared,trashed,size,sha256Checksum,appProperties,version').execute()
        info = metadata()
        size = int(info['size'])
        if (str(info.get('version')) != version
                or not sealing.OVERHEAD < size <= recipes.MAX_RECIPE+sealing.OVERHEAD+65536):
            raise ValueError('Recipe identity or size changed')
        digest = _verified_metadata(info, drive, key, name, size)
        with tempfile.TemporaryDirectory(dir=work_directory) as directory:
            sealed, packed = Path(directory)/'recipe.aesgcm', Path(directory)/'recipe.gz'
            drive.download(key, sealed, max_bytes=size)
            if sealed.stat().st_size != size or archive.digest(sealed) != digest:
                raise ValueError('Recipe readback mismatch')
            sealing.unseal(sealed, packed, sealing.authenticated_recovery_digest(sealed), recovery=True)
            recipe = _read(packed)
        if match[1]:
            old, base = recipe['originalSelector'], recipe['baseSelector']
            _pair(old, base)
            if (recipe.get('legacyPairVersion') != 1
                    or old['sha256'] != match[2] or base['sha256'] != match[3]):
                raise ValueError('Legacy recipe binding mismatch')
            old_id, base_id = old['archiveId'], base['archiveId']
            # Receipt IDs are also protected dependencies.
            if file_id in (old['receiptId'], base['receiptId']):
                incoming.append(key)
        else:
            old_id, base_id = recipe['originalDriveFileId'], recipe['baseDriveFileId']
        if (recipe['originalSha256'] != match[2] or recipe['baseSha256'] != match[3]
                or not all(isinstance(i, str) and re.fullmatch('[A-Za-z0-9_-]{10,200}', i)
                           for i in (old_id, base_id))
                or len({old_id, base_id, key}) != 3 or match[2] == match[3]
                or metadata() != info):
            raise ValueError('Recovery recipe dependency changed')
        if base_id == file_id or match[3] == checksum:
            incoming.append(key)
    if _recipe_inventory(drive) != inventory:
        raise ValueError('Recipe inventory changed during audit')
    return tuple(sorted(set(incoming)))


def recover(drive, file_id, checksum, destination, *, replacement_only=False):
    """Verify reconstruction without accessing the original when explicitly requested.

    No mutation or deletion authorization is implied by this read-only proof.
    The excluded object is never queried or downloaded, even in a cyclic chain.
    """
    from googleapiclient.errors import HttpError
    from archive_rotation import _download, _identity

    destination = Path(destination)
    if destination.exists():
        raise FileExistsError(destination)
    original = checksum
    excluded = file_id if replacement_only else None
    stack = []
    seen = set()
    seen_ids = set()
    with tempfile.TemporaryDirectory(dir=destination.parent) as directory:
        work = Path(directory)
        current = work/'base.zip'
        while True:
            if (not re.fullmatch('[0-9a-f]{64}',checksum) or checksum in seen or
                    not re.fullmatch('[A-Za-z0-9_-]{10,200}',file_id) or file_id in seen_ids):
                raise ValueError('Invalid recovery chain')
            seen.add(checksum)
            seen_ids.add(file_id)
            if file_id == excluded:
                packed,checksum,file_id = _recipe_for(drive,checksum,file_id,work,len(stack), forbidden_ids=seen_ids)
                stack.append(packed)
                continue
            proof = {'driveFileId':file_id, 'archiveSha256':checksum}
            try:
                identity = _identity(drive,proof)
            except HttpError as error:
                if error.resp.status not in (404,410):
                    raise
            else:
                _download(drive,proof,identity,current)
                break
            packed,checksum,file_id = _recipe_for(drive,checksum,file_id,work,len(stack), forbidden_ids=seen_ids)
            stack.append(packed)
        for packed in reversed(stack):
            restored = work/'previous.zip'
            recipes.restore(_read(packed),current,restored)
            restored.replace(current)
        if archive.digest(current) != original:
            raise ValueError('Original receipt mismatch')
        os.link(current,destination)


if __name__ == '__main__':
    from archive_worker import metadata_db
    from archive_runtime import drive_client
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('receipt',type=Path)
    parser.add_argument('destination',type=Path)
    parser.add_argument('--replacement-only', action='store_true',
                        help='Require remote recipe; never read original archive object')
    args=parser.parse_args()
    proof=json.loads(args.receipt.read_bytes())
    recover(drive_client(metadata_db),proof['driveFileId'],proof['archiveSha256'],args.destination,
            replacement_only=args.replacement_only)
