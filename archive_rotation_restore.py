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


def _recipe_for(drive, old_sha, old_id, work, index):
    prefix = 'bob-covered-'+old_sha+'-'
    if not re.fullmatch('[A-Za-z0-9_-]{10,200}',drive.folder_id):
        raise ValueError('Invalid private folder')
    reply = drive.api.files().list(q=f"'{drive.folder_id}' in parents and trashed=false and name contains '{prefix}'",
                                   fields='nextPageToken,files(id,name)',pageSize=2).execute()
    matches = reply.get('files',[])
    if reply.get('nextPageToken') or len(matches) != 1:
        raise ValueError('Unique recovery recipe required')
    found = matches[0]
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
                    not re.fullmatch('[A-Za-z0-9_-]{10,200}',file_id)):
                raise ValueError('Invalid recovery chain')
            seen.add(checksum)
            seen_ids.add(file_id)
            if file_id == excluded:
                packed,checksum,file_id = _recipe_for(drive,checksum,file_id,work,len(stack))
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
            packed,checksum,file_id = _recipe_for(drive,checksum,file_id,work,len(stack))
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
