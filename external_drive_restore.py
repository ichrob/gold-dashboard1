"""Verify one already uploaded encrypted backup on an external PostgreSQL receiver.

Input is the private, independently trusted upload binding (Drive folder and
file IDs and plaintext ZIP SHA-256). Run on the approved receiver with a local
disposable PostgreSQL instance and its separately escrowed recovery root.
No source database access, upload, scheduler, rotation, or cutover.
"""
import argparse
import json
import os
from pathlib import Path
import re
import shutil
import tempfile

from archive_rotation import _download, _identity
import evidence_archive as archive


def verify(drive, binding, work_directory, *, database, port=5432):
    if os.environ.get('RENDER') or os.environ.get('RENDER_SERVICE_ID'):
        raise ValueError('External receiver required')
    if not isinstance(database, str) or not re.fullmatch(r'[A-Za-z_][A-Za-z_0-9]{0,62}', database):
        raise ValueError('Dedicated receiver database name required')
    if type(port) is not int or not 1 <= port <= 65535:
        raise ValueError('Invalid receiver port')
    # Pass both values explicitly: libpq must not use PGHOSTADDR from the
    # environment to route otherwise local-looking COPY traffic elsewhere.
    dsn = f'host=127.0.0.1 hostaddr=127.0.0.1 port={port} dbname={database}'
    if (not isinstance(binding, dict)
            or not all(isinstance(binding.get(k), str) and re.fullmatch(r'[A-Za-z0-9_-]{10,200}', binding[k])
                       for k in ('driveFolderId', 'driveFileId'))
            or binding['driveFolderId'] != drive.folder_id
            or not isinstance(binding.get('archiveSha256'), str)
            or not re.fullmatch(r'[a-f0-9]{64}', binding['archiveSha256'])):
        raise ValueError('Invalid private archive binding')
    if not os.environ.get('BOB_ARCHIVE_RECOVERY_ROOT_TOKEN'):
        raise ValueError('Receiver recovery key unavailable')
    original = _identity(drive, binding)
    cipher_sha, size, version, _ = original
    if not isinstance(version, str) or not re.fullmatch(r'[1-9][0-9]*', version):
        raise ValueError('Drive object version unavailable')
    if shutil.disk_usage(work_directory).free < 2 * size + 2 * archive.SEGMENT_BYTES + 64 * 1024**2:
        raise ValueError('Insufficient receiver scratch space')
    proofs = []
    for _ in range(2):
        # Disjoint temporary directories and DB sessions. The second restore
        # must fetch durable ciphertext again even if the first one succeeded.
        with tempfile.TemporaryDirectory(dir=work_directory) as directory:
            path = Path(directory) / 'verified.zip'
            _download(drive, binding, original, path)
            proof = archive.restore_check(path, binding['archiveSha256'], dsn)
            if _identity(drive, binding)[:3] != original[:3]:
                raise ValueError('Drive object changed during receiver verification')
            if proof['restoreVerified'] is not True or proof['archiveSha256'] != binding['archiveSha256']:
                raise ValueError('Receiver restore incomplete')
            proofs.append(proof)
    first, second = proofs
    if any(first[k] != second[k] for k in ('manifestSha256', 'tables', 'segments', 'rows', 'scope')):
        raise ValueError('Independent receiver restores disagree')
    return dict(archiveSha256=second['archiveSha256'], manifestSha256=second['manifestSha256'],
                driveFileId=binding['driveFileId'], driveVersion=version, ciphertextSha256=cipher_sha,
                ciphertextBytes=size, tables=second['tables'], segments=second['segments'], rows=second['rows'],
                firstVerifiedAt=first['verifiedAt'], secondVerifiedAt=second['verifiedAt'],
                receiverRestoresVerified=2, recoveryKeyVerified=True, deletionPermitted=False)


if __name__ == '__main__':
    from drive_evidence_archive import GoogleDrive
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('binding', type=Path, help='Trusted private upload binding or original receipt JSON')
    parser.add_argument('--database', required=True, help='Dedicated loopback restore database')
    parser.add_argument('--port', type=int, default=5432)
    parser.add_argument('--scratch', type=Path, required=True)
    args = parser.parse_args()
    try:
        result = verify(GoogleDrive(), json.loads(args.binding.read_text()), args.scratch,
                        database=args.database, port=args.port)
    except Exception as error:
        raise SystemExit(f'Receiver restore blocked: {type(error).__name__}') from None
    print(json.dumps(result, sort_keys=True))
