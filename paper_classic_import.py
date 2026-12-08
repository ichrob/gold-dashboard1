"""One-time, fail-closed import of the four verified December continuations."""
import argparse
import fcntl
import os
import sqlite3
from pathlib import Path

import paper_classic_accounts as accounts
import paper_classic_writer as writer


def install(handoff, root=None):
    root=Path(root or writer.ROOT); os.umask(0o077)
    ledger=root/'ledger.sqlite3'
    if not ledger.is_file(): raise RuntimeError('registered ledger absent; restore required')
    with (root/'session.lock').open('a') as session, (root/'writer.lock').open('a') as lock:
        try:
            fcntl.flock(session,fcntl.LOCK_EX|fcntl.LOCK_NB)
            fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
        except BlockingIOError:
            raise RuntimeError('classic writer is running; controlled service stop required') from None
        with sqlite3.connect(ledger,timeout=45,isolation_level=None) as db:
            db.execute('BEGIN IMMEDIATE')
            identity=db.execute('SELECT cohort,owner FROM writer_identity').fetchall()
            if identity!=[(writer.COHORT,(root/'owner').read_text().strip())]:
                raise RuntimeError('wrong registered ledger')
            writer.initialize(db)
            installed=accounts.import_handoff(db,Path(handoff))
            accounts.assert_ready(db)
            db.commit()
    return installed


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('handoff',type=Path)
    args=parser.parse_args()
    print('Imported verified continuation profiles:',','.join(install(args.handoff)))


if __name__=='__main__': main()
