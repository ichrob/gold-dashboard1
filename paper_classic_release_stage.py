"""Owner-operated, offline staging of the reviewed Classic release; never activates it."""
import argparse
import fcntl
import hashlib
import json
import os
import shutil
import sqlite3
import stat
import tempfile
from contextlib import closing, ExitStack
from pathlib import Path

COMMIT = '7599394cd90ed2436eb44d423448f3b89ea9a19f'
TREE = '4a805a0cc30fa36c9bac2fb3d63d5138098fec86'
COHORT = 'classic-repeat-20261207'
ROOT = Path.home() / '.local/share/bob-classic-repeat'
MAX_BYTES = 25_000_000
MAX_FILES = 3000
REQUIRED = frozenset(('paper_classic_handset.py', 'paper_classic_prepare.py',
    'paper_classic_session.py', 'paper_classic_writer.py',
    'paper_classic_diagnostics.py', 'paper_classic_daily_report.py'))


def git_hash(kind, data):
    return hashlib.sha1(kind.encode('ascii') + b' ' + str(len(data)).encode('ascii') + b'\0' + data).hexdigest()


def tree_hash(source, destination=None):
    """Hash the complete all-100644 Git tree and optionally copy it into a fresh stage."""
    total = count = 0
    top_names = set()

    def visit(src, dst, depth):
        nonlocal total, count
        if depth > 30:
            raise ValueError('source nesting limit')
        entries = []
        for p in src.iterdir():
            if p.name == '.git' or p.is_symlink():
                raise ValueError('unexpected source path')
            mode = p.lstat().st_mode
            name = os.fsencode(p.name)
            if depth == 0:
                top_names.add(p.name)
            if stat.S_ISDIR(mode):
                target = dst / p.name if dst is not None else None
                if target is not None:
                    target.mkdir(mode=0o700)
                digest = visit(p, target, depth + 1)
                entries.append((name + b'/', b'40000 ' + name + b'\0' + bytes.fromhex(digest)))
            elif stat.S_ISREG(mode):
                count += 1
                if count > MAX_FILES:
                    raise ValueError('source file limit')
                # Open the final path without following symlinks. Hash exactly the copied bytes.
                with os.fdopen(os.open(p, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK), 'rb') as stream:
                    if not stat.S_ISREG(os.fstat(stream.fileno()).st_mode):
                        raise ValueError('unexpected source file type')
                    data = stream.read(MAX_BYTES - total + 1)
                total += len(data)
                if total > MAX_BYTES:
                    raise ValueError('source size limit')
                if dst is not None:
                    with (dst / p.name).open('xb') as out:
                        out.write(data)
                    (dst / p.name).chmod(0o600)
                entries.append((name, b'100644 ' + name + b'\0' + bytes.fromhex(git_hash('blob', data))))
            else:
                raise ValueError('unexpected source file type')
        if not entries:
            raise ValueError('unexpected empty directory')
        return git_hash('tree', b''.join(value for _, value in sorted(entries)))

    if source.is_symlink() or not source.is_dir():
        raise ValueError('source directory missing')
    digest = visit(source, destination, 0)
    if not REQUIRED.issubset(top_names):
        raise ValueError('release modules missing')
    return digest, count, total


def regular(path):
    if not stat.S_ISREG(path.lstat().st_mode):
        raise ValueError('unexpected local file type')
    return path


def stage(source, root=ROOT):
    """Stage only the pinned release while existing sessions are stopped; do not activate."""
    source, root = Path(source), Path(root)
    if root.is_symlink() or not root.is_dir():
        raise ValueError('registered root missing')
    # Source must be an extracted, complete original archive outside the account root.
    if source.resolve().is_relative_to(root.resolve()) or root.resolve().is_relative_to(source.resolve()):
        raise ValueError('source overlaps account root')
    with ExitStack() as stack:
        for name in ('session.lock', 'writer.lock'):
            lock = stack.enter_context(regular(root / name).open('rb'))
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        owner = regular(root / 'owner').read_text().strip()
        ledger = regular(root / 'ledger.sqlite3')
        if not owner:
            raise ValueError('registered owner missing')
        with closing(sqlite3.connect(ledger.resolve().as_uri() + '?mode=ro', uri=True, timeout=1)) as db:
            db.execute('PRAGMA query_only=ON')
            if db.execute('SELECT cohort,owner FROM writer_identity').fetchall() != [(COHORT, owner)]:
                raise ValueError('wrong registered ledger')
        releases = root / 'releases'
        if releases.is_symlink() or not releases.is_dir():
            raise ValueError('registered releases directory missing')
        target = releases / COMMIT
        if target.exists() or target.is_symlink():
            digest, count, total = tree_hash(target)
            if digest != TREE:
                raise ValueError('existing candidate differs')
            return dict(status='already-staged-not-activated', commit=COMMIT, files=count, bytes=total)
        # Temporary copy stays private; no mutation to launcher, policy, list or ledger.
        temp = Path(tempfile.mkdtemp(prefix='.stage-', dir=releases))
        try:
            digest, count, total = tree_hash(source, temp)
            if digest != TREE or tree_hash(temp) != (digest, count, total):
                raise ValueError('release tree mismatch')
            if target.exists() or target.is_symlink():
                raise ValueError('candidate appeared during staging')
            os.rename(temp, target)
        finally:
            if temp.exists():
                shutil.rmtree(temp)
        return dict(status='staged-not-activated', commit=COMMIT, files=count, bytes=total)


if __name__ == '__main__':
    os.umask(0o077)
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('source', type=Path, help='complete local archive tree of the approved commit')
    args = parser.parse_args()
    print(json.dumps(stage(args.source)))
