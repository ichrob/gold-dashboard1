"""User-visible foreground session for the Samsung classic paper writer."""
import datetime as dt
import fcntl
import json
import sqlite3
import os
import sys
import time

import paper_classic_diagnostics as diagnostics
import paper_classic_handset as handset
import paper_classic_writer as writer

PROCESS_CODES=frozenset(('permission-denied','policy-invalid','ledger-invalid',
                         'evaluator-failed','unexpected-error','unknown-result',
                         'writer-busy','receipt-invalid','diagnostics-unavailable',
                         'resource-unavailable'))
DATA_CODES=frozenset(('source-timeout','source-unavailable','spot-unavailable',
                      'candle-unavailable','input-expired'))


def write_health(state, code, updated_at, next_at=None, receipt=None):
    """Atomic, bounded, non-financial status for local recovery diagnostics."""
    if state not in ('running','market-pause','data-block','process-failure','stopped'):
        raise ValueError('invalid health state')
    payload=dict(version='classic-local-health-v2',state=state,code=code,updatedAt=updated_at)
    if next_at is not None: payload['nextAt']=next_at
    if receipt:
        allowed=('receiptStatus','missingReceipts','invalidReceipts','blockedReceipts',
                 'lastEightSlot','lastEightAt')
        payload.update({key:receipt[key] for key in allowed if key in receipt})
    target=writer.ROOT/'health.json'; tmp=target.with_suffix('.'+str(os.getpid())+'.tmp')
    raw=json.dumps(payload,sort_keys=True,separators=(',',':'))
    if len(raw)>512: raise ValueError('health record too large')
    tmp.write_text(raw); os.chmod(tmp,0o600); os.replace(tmp,target)


def health_state(code, receipt=None):
    if code=='outside-session': return 'market-pause'
    if code in DATA_CODES: return 'data-block'
    if code in PROCESS_CODES: return 'process-failure'
    if code=='observation-committed' and receipt and receipt.get('receiptStatus')=='complete':
        return 'running'
    # Duplicate/busy/missing evidence proves neither a new cycle nor 8/8 health.
    return 'data-block'


def retry_seconds(code, consecutive):
    return min(300,30*(2**max(0,min(consecutive,5)-1))) if code in PROCESS_CODES else 30


def next_check(now):
    local=dt.datetime.fromtimestamp(now/1000,writer.ZONE)
    if now>=writer.EARLIEST and writer.trading_date(local.date()) and 8<=local.hour<22:
        return now
    day=local.date()
    if local.hour>=22: day+=dt.timedelta(days=1)
    while not writer.trading_date(day):
        day+=dt.timedelta(days=1)
    opening=dt.datetime.combine(day,dt.time(8),writer.ZONE)
    return max(writer.EARLIEST,int(opening.timestamp()*1000))


def wait_until_wall_time(due):
    # Android may suspend CLOCK_MONOTONIC while the screen is off. Recheck
    # UTC on resume instead of sleeping the entire weekend on that clock.
    while True:
        remaining=due/1000-time.time()
        if remaining<=0:
            return
        time.sleep(min(30,remaining))


def main():
    os.umask(0o077)
    sys.addaudithook(handset.guard)
    with (writer.ROOT/'session.lock').open('a') as master:
        try: fcntl.flock(master,fcntl.LOCK_EX|fcntl.LOCK_NB)
        except BlockingIOError:
            print('Die Buchungssitzung läuft bereits.',flush=True)
            return
        external=None
        if os.environ.get('BOB_CLASSIC_EXTERNAL')=='1':
            # A redacted start receipt makes a later, controlled systemd
            # restart independently distinguishable from a continuous process.
            # It has no account fields and never changes the paper ledger.
            import paper_classic_external as external
            external.record_start(writer.ROOT)
        consecutive=0
        while True:
            started_ms=int(time.time()*1000); now=started_ms
            resource_started=external.resource_begin() if external else None
            code='unexpected-error'; result=None; due=None
            try:
                proof=json.loads((writer.ROOT/'policy.json').read_text())
                if now>=proof['state']['validationEnds']:
                    write_health('data-block','policy-expired',now,now+300000)
                    print('Neue Originalregel erforderlich.',flush=True)
                    wait_until_wall_time(now+300000); consecutive=0; continue
                with sqlite3.connect('file:'+str(writer.ROOT/'ledger.sqlite3')+'?mode=ro',uri=True) as db:
                    writer.accounts.assert_ready(db)
                    done=[]
                    for profile in writer.ACTIVE_PROFILES:
                        table=writer.profiles.names(profile)['bob_paper_control']
                        row=db.execute(f'SELECT payload FROM {table} WHERE id=1').fetchone()
                        done.append(row and json.loads(row[0]).get('status')=='completed')
                    if all(done):
                        write_health('stopped','all-eight-completed',now,now+300000)
                        print('Alle acht Studien sind abgeschlossen.',flush=True)
                        wait_until_wall_time(now+300000); consecutive=0; continue
                due=next_check(now)
                if due>now:
                    write_health('market-pause','outside-session',now,due)
                    print('Nächster Handelstag',dt.datetime.fromtimestamp(due/1000,writer.ZONE).isoformat(),flush=True)
                    wait_until_wall_time(due); consecutive=0; continue
                code='writer-busy'
                with (writer.ROOT/'writer.lock').open('a') as lock:
                    try: fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
                    except BlockingIOError: pass
                    else:
                        result=handset.live(); code=diagnostics.result_code(result)
                print(dt.datetime.now(writer.ZONE).isoformat(),code,flush=True)
            except Exception as exc:
                code=diagnostics.error_code(exc)
                print(dt.datetime.now(writer.ZONE).isoformat(),'Prüfung offen:',code,flush=True)
            ended_ms=int(time.time()*1000)
            receipt=None; diagnostic_code=code
            try:
                rows=result.get('profileEvidence') if code=='observation-committed' and isinstance(result,dict) else None
                try: receipt=diagnostics.record(writer.ROOT,started_ms,ended_ms,code,rows)
                except ValueError:
                    if rows is None: raise
                    receipt=diagnostics.record(writer.ROOT,started_ms,ended_ms,code)
                    receipt.update(receiptStatus='invalid',missingReceipts=0,
                                   invalidReceipts=len(diagnostics.PROFILES))
                    diagnostic_code='receipt-invalid'
                    print('Lokaler Profilnachweis nicht gespeichert.',flush=True)
            except (sqlite3.Error,OSError,ValueError):
                diagnostic_code='diagnostics-unavailable'
                receipt=dict(receiptStatus='unavailable',missingReceipts=len(diagnostics.PROFILES),
                             invalidReceipts=0,blockedReceipts=0)
                print('Lokale Diagnose nicht gespeichert.',flush=True)
            consecutive=consecutive+1 if diagnostic_code in PROCESS_CODES else 0
            delay=retry_seconds(diagnostic_code,consecutive)
            state=health_state(diagnostic_code,receipt)
            try: write_health(state,diagnostic_code,ended_ms,ended_ms+delay*1000,receipt)
            except OSError: print('Lokaler Status nicht gespeichert.',flush=True)
            if external:
                try:
                    complete=receipt and receipt.get('receiptStatus')=='complete'
                    slot=receipt.get('lastEightSlot') if complete else None
                    status='committed' if complete else ('failed' if diagnostic_code in PROCESS_CODES else 'blocked')
                    external.record_resource(writer.ROOT,resource_started,slot,status)
                except (OSError,sqlite3.Error,ValueError,RuntimeError):
                    diagnostic_code='resource-unavailable'; state='process-failure'
                    try: write_health(state,diagnostic_code,ended_ms,ended_ms+delay*1000,receipt)
                    except OSError: pass
                    print('Externer Ressourcenbeleg nicht gespeichert.',flush=True)
            wait_until_wall_time(ended_ms+delay*1000)


if __name__=='__main__':
    main()

