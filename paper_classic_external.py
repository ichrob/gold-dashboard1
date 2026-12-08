"""Fail-closed backup, restore and acceptance gates for the external writer.

This module prepares a portable Linux ARM64 runtime.  It never creates a VM,
starts a second writer, downloads inputs, transfers authority or places orders.
"""
import argparse
import fcntl
import hashlib
import json
import os
import platform
import shutil
import sqlite3
import tempfile
import time
from pathlib import Path

COHORT='classic-repeat-20261207'
PROFILES=('trend800nov','normal1000nov','ema3000nov','noema5000nov',
          'trend1000dec','normal1000dec','early1000dec','early5m1000nov')
CONTINUATIONS=frozenset(('trend1000dec','normal1000dec','early1000dec','early5m1000nov'))
STATE_FILES=('ledger.sqlite3','policy.json','products.json','owner')
# Diagnostics deliberately start fresh on the external host.  Copying their
# live SQLite file would neither transfer financial state nor prove a target
# cycle, and a byte copy could race the independent diagnostics writer.
RESEARCH_STATE='early-warning-review-v1.sqlite3'
OPTIONAL_FILES=(RESEARCH_STATE,)
BACKUP_KIND='classic-external-backup-v1'
AUTHORITY_KIND='classic-external-authority-v1'


def canonical(value):
    return json.dumps(value,sort_keys=True,separators=(',',':'),allow_nan=False)


def digest(path):
    with Path(path).open('rb') as stream:
        return hashlib.file_digest(stream,'sha256').hexdigest()


def _write(path,raw):
    path=Path(path)
    with path.open('xb') as stream:
        stream.write(raw); stream.flush(); os.fsync(stream.fileno())
    os.chmod(path,0o600)


def _table(profile,kind):
    return f'bob_paper_{profile}_{kind}'


def validate_ledger(root):
    """Validate one exact eight-profile state without exposing balances."""
    root=Path(root); owner=(root/'owner').read_text().strip()
    if not owner or len(owner)>256 or '\n' in owner:
        raise ValueError('invalid owner identity')
    path=root/'ledger.sqlite3'
    db=sqlite3.connect('file:'+str(path)+'?mode=ro',uri=True,timeout=2)
    try:
        db.execute('PRAGMA query_only=ON')
        if db.execute('PRAGMA quick_check').fetchone()!=('ok',):
            raise ValueError('ledger integrity check failed')
        if db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='writer_identity'").fetchone() is None:
            raise ValueError('writer identity absent')
        if db.execute('SELECT cohort,owner FROM writer_identity').fetchall()!=[(COHORT,owner)]:
            raise ValueError('writer identity changed')
        imported=set()
        if db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='continuation_import'").fetchone():
            imported={row[0] for row in db.execute('SELECT profile FROM continuation_import')}
        if imported!=CONTINUATIONS:
            raise ValueError('four continuation identities absent')
        identities=[]
        for profile in PROFILES:
            table=_table(profile,'control')
            if db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name=?",(table,)).fetchone() is None:
                raise ValueError('profile control absent')
            rows=db.execute(f'SELECT id,payload FROM {table}').fetchall()
            if len(rows)!=1 or rows[0][0]!=1:
                raise ValueError('profile control cardinality changed')
            value=json.loads(rows[0][1])
            if value.get('portfolio')!=profile or value.get('status')=='completed':
                raise ValueError('active profile identity changed')
            if profile not in CONTINUATIONS and value.get('campaign')!=COHORT:
                raise ValueError('repeat cohort changed')
            identities.append({key:value.get(key) for key in
                ('portfolio','version','campaign','startAt','endAt','enabled','status','initialCapital')})
        receipt_count=latest_slot=0
        if db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='receipts'").fetchone():
            receipt_count,latest_slot=db.execute('SELECT COUNT(*),COALESCE(MAX(slot),0) FROM receipts').fetchone()
    finally:
        db.close()
    for name in ('policy.json','products.json'):
        value=json.loads((root/name).read_text())
        if not isinstance(value,dict): raise ValueError('invalid original input')
    identity=hashlib.sha256(canonical(dict(cohort=COHORT,owner=owner,profiles=identities)).encode()).hexdigest()
    return dict(identitySha256=identity,profiles=len(identities),receiptCount=receipt_count,lastReceiptSlot=latest_slot)


def _locked(path,timeout=10):
    stream=Path(path).open('a')
    deadline=time.monotonic()+timeout
    while True:
        try:
            fcntl.flock(stream,fcntl.LOCK_EX|fcntl.LOCK_NB); return stream
        except BlockingIOError:
            if time.monotonic()>=deadline:
                stream.close(); raise TimeoutError('writer lock not available')
            time.sleep(.05)


def backup(root,destination):
    """Create a private, atomic SQLite backup while serializing with the writer."""
    root=Path(root); destination=Path(destination)
    if destination.exists(): raise FileExistsError('backup destination exists')
    destination.parent.mkdir(parents=True,exist_ok=True,mode=0o700)
    lock=_locked(root/'writer.lock')
    temporary=Path(tempfile.mkdtemp(prefix='.'+destination.name+'-',dir=destination.parent))
    try:
        before=validate_ledger(root)
        target=temporary/'ledger.sqlite3'
        source=sqlite3.connect('file:'+str(root/'ledger.sqlite3')+'?mode=ro',uri=True,timeout=2)
        copied=sqlite3.connect(target)
        try: source.backup(copied)
        finally: copied.close(); source.close()
        os.chmod(target,0o600)
        for name in STATE_FILES[1:]+OPTIONAL_FILES:
            source_path=root/name
            if source_path.exists():
                if name==RESEARCH_STATE:
                    source=sqlite3.connect('file:'+str(source_path)+'?mode=ro',uri=True,timeout=2)
                    copied=sqlite3.connect(temporary/name)
                    try: source.backup(copied)
                    finally: copied.close(); source.close()
                else:
                    shutil.copyfile(source_path,temporary/name)
                os.chmod(temporary/name,0o600)
        after=validate_ledger(temporary)
        if before!=after: raise ValueError('ledger changed during backup')
        files={name:digest(temporary/name) for name in STATE_FILES+OPTIONAL_FILES if (temporary/name).exists()}
        manifest=dict(kind=BACKUP_KIND,cohort=COHORT,createdAt=int(time.time()*1000),
                      identitySha256=before['identitySha256'],profiles=before['profiles'],
                      receiptCount=before['receiptCount'],lastReceiptSlot=before['lastReceiptSlot'],files=files)
        _write(temporary/'manifest.json',canonical(manifest).encode())
        for item in temporary.iterdir():
            with item.open('rb') as stream: os.fsync(stream.fileno())
        os.replace(temporary,destination)
        return dict(manifestSha256=digest(destination/'manifest.json'),**manifest)
    except Exception:
        shutil.rmtree(temporary,ignore_errors=True); raise
    finally:
        fcntl.flock(lock,fcntl.LOCK_UN); lock.close()


def _read_manifest(source):
    source=Path(source); raw=(source/'manifest.json').read_bytes(); value=json.loads(raw)
    if (value.get('kind')!=BACKUP_KIND or value.get('cohort')!=COHORT or
            value.get('profiles')!=len(PROFILES) or not isinstance(value.get('files'),dict)):
        raise ValueError('wrong backup manifest')
    expected=set(STATE_FILES)
    if not expected.issubset(value['files']) or set(value['files'])-expected-set(OPTIONAL_FILES):
        raise ValueError('wrong backup file set')
    for name,sha in value['files'].items():
        if '/' in name or not (source/name).is_file() or digest(source/name)!=sha:
            raise ValueError('backup file digest mismatch')
    return value,hashlib.sha256(raw).hexdigest()


def restore(source,target):
    """Restore into an absent state directory; never overwrite live state."""
    source=Path(source); target=Path(target)
    if target.exists(): raise FileExistsError('restore target exists')
    manifest,manifest_sha=_read_manifest(source)
    target.parent.mkdir(parents=True,exist_ok=True,mode=0o700)
    temporary=Path(tempfile.mkdtemp(prefix='.'+target.name+'-',dir=target.parent))
    try:
        for name in manifest['files']:
            shutil.copyfile(source/name,temporary/name); os.chmod(temporary/name,0o600)
        state=validate_ledger(temporary)
        if state['identitySha256']!=manifest['identitySha256']:
            raise ValueError('restored identity mismatch')
        restored=dict(kind='classic-external-restored-v1',manifestSha256=manifest_sha,
                      identitySha256=state['identitySha256'],restoredAt=int(time.time()*1000))
        _write(temporary/'restored.json',canonical(restored).encode())
        os.replace(temporary,target)
        return restored
    except Exception:
        shutil.rmtree(temporary,ignore_errors=True); raise


def validate_authority(root):
    """Require the existing owner to attest that the old writer is stopped.

    No command in this module creates this attestation.  Consequently merely
    installing the release or restoring a backup cannot start a second writer.
    """
    root=Path(root); restored=json.loads((root/'restored.json').read_text())
    authority=json.loads((root/'authority.json').read_text())
    required={'kind','cohort','manifestSha256','identitySha256','oldWriterStopped',
              'sourceStoppedAt','issuedAt','targetNode'}
    if set(authority)!=required or authority['kind']!=AUTHORITY_KIND or authority['cohort']!=COHORT:
        raise ValueError('invalid authority receipt')
    if authority['oldWriterStopped'] is not True or not authority['targetNode']:
        raise ValueError('old writer stop not attested')
    if authority['manifestSha256']!=restored['manifestSha256'] or authority['identitySha256']!=restored['identitySha256']:
        raise ValueError('authority does not match restored state')
    if not all(type(authority[key]) is int and authority[key]>0 for key in ('sourceStoppedAt','issuedAt')):
        raise ValueError('invalid authority clock')
    if authority['issuedAt']<authority['sourceStoppedAt']:
        raise ValueError('authority precedes source stop')
    return authority


def preflight(root,require_authority=False,system=None,machine=None):
    system=platform.system() if system is None else system
    machine=platform.machine().lower() if machine is None else machine.lower()
    if system!='Linux' or machine not in ('aarch64','arm64'):
        raise RuntimeError('external writer requires Linux ARM64')
    state=validate_ledger(root)
    if require_authority: validate_authority(root)
    return dict(platform='linux-arm64',authority=bool(require_authority),**state)


def record_start(root):
    """Persist a small non-financial start receipt after the session lock wins."""
    root=Path(root); started=int(time.time()*1000)
    boot=Path('/proc/sys/kernel/random/boot_id').read_text().strip()
    boot_sha=hashlib.sha256(boot.encode()).hexdigest()
    db=sqlite3.connect(root/'runtime-diagnostics.sqlite3',timeout=1)
    try:
        with db:
            db.execute('CREATE TABLE IF NOT EXISTS starts(started_ms INTEGER PRIMARY KEY,boot_sha TEXT NOT NULL)')
            db.execute('INSERT INTO starts VALUES(?,?)',(started,boot_sha))
            db.execute('DELETE FROM starts WHERE started_ms NOT IN (SELECT started_ms FROM starts ORDER BY started_ms DESC LIMIT 32)')
    finally: db.close()
    return dict(startedAt=started,bootSha256=boot_sha)


def acceptance(root,minimum_cycles=3):
    """Read-only proof gate: restart plus fresh 8/8 and six-arm cycles."""
    root=Path(root); authority=validate_authority(root)
    with sqlite3.connect('file:'+str(root/'runtime-diagnostics.sqlite3')+'?mode=ro',uri=True) as db:
        starts=[row[0] for row in db.execute('SELECT started_ms FROM starts ORDER BY started_ms')]
    if len(starts)<2: raise RuntimeError('external restart not yet proven')
    restart=starts[-1]
    with sqlite3.connect('file:'+str(root/'cycle-diagnostics.sqlite3')+'?mode=ro',uri=True) as db:
        rows=db.execute('SELECT observation_slot,MIN(observation_at),COUNT(*),COUNT(DISTINCT profile),SUM(source_verified) '
                        'FROM profile_cycles WHERE observation_at>=? GROUP BY observation_slot ORDER BY observation_slot',
                        (max(restart,authority['issuedAt']),)).fetchall()
    good=[row for row in rows if row[2:]==(len(PROFILES),len(PROFILES),len(PROFILES))]
    slots={row[0] for row in good}
    with sqlite3.connect('file:'+str(root/'ledger.sqlite3')+'?mode=ro',uri=True) as db:
        classic={slot:digest for slot,digest in db.execute(
            'SELECT slot,input_sha FROM receipts WHERE slot IN ('+
            ','.join('?' for _ in slots)+')',tuple(slots))} if slots else {}
    review_path=root/RESEARCH_STATE
    if not review_path.is_file(): raise RuntimeError('external six-arm receipts absent')
    with sqlite3.connect('file:'+str(review_path)+'?mode=ro',uri=True) as db:
        if db.execute('PRAGMA quick_check').fetchone()!=('ok',):
            raise RuntimeError('external six-arm state integrity failed')
        research={slot:(digest,state) for slot,digest,state in db.execute(
            'SELECT slot,input_sha,state FROM review_receipts WHERE slot IN ('+
            ','.join('?' for _ in slots)+')',tuple(slots))} if slots else {}
    integrated=[row for row in good if row[0] in classic and
                research.get(row[0])==(classic[row[0]],'committed')]
    if len(integrated)<minimum_cycles:
        raise RuntimeError('three fresh external 8/8 plus six-arm cycles not yet proven')
    return dict(accepted=True,profiles=len(PROFILES),freshCycles=len(good),restartAt=restart,
                researchCycles=len(integrated),firstAcceptedAt=integrated[0][1],
                lastAcceptedAt=integrated[-1][1])


def main():
    parser=argparse.ArgumentParser(); parser.add_argument('--root',type=Path,required=True)
    sub=parser.add_subparsers(dest='command',required=True)
    p=sub.add_parser('backup'); p.add_argument('--destination',type=Path,required=True)
    p=sub.add_parser('restore'); p.add_argument('--source',type=Path,required=True)
    p=sub.add_parser('preflight'); p.add_argument('--require-authority',action='store_true')
    sub.add_parser('acceptance')
    args=parser.parse_args(); os.umask(0o077)
    if args.command=='backup': result=backup(args.root,args.destination)
    elif args.command=='restore': result=restore(args.source,args.root)
    elif args.command=='preflight': result=preflight(args.root,args.require_authority)
    else: result=acceptance(args.root)
    print(canonical(result))


if __name__=='__main__': main()
