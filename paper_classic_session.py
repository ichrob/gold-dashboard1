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
        while True:
            now=int(time.time()*1000)
            proof=json.loads((writer.ROOT/'policy.json').read_text())
            if now>=proof['state']['validationEnds']:
                print('Neue Originalregel erforderlich.',flush=True)
                return
            with sqlite3.connect('file:'+str(writer.ROOT/'ledger.sqlite3')+'?mode=ro',uri=True) as db:
                done=[]
                for profile in writer.CAPITAL:
                    table=writer.profiles.names(profile)['bob_paper_control']
                    row=db.execute(f'SELECT payload FROM {table} WHERE id=1').fetchone()
                    done.append(row and json.loads(row[0]).get('status')=='completed')
                if all(done):
                    print('Alle vier Studien sind abgeschlossen.',flush=True)
                    return
            due=next_check(now)
            if due>now:
                print('Nächster Handelstag',dt.datetime.fromtimestamp(due/1000,writer.ZONE).isoformat(),flush=True)
                wait_until_wall_time(due)
                continue
            started_ms=int(time.time()*1000)
            code='writer-busy'
            result=None
            with (writer.ROOT/'writer.lock').open('a') as lock:
                try:
                    fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
                except BlockingIOError:
                    pass
                else:
                    try:
                        result=handset.live()
                        code=diagnostics.result_code(result)
                        print(dt.datetime.now(writer.ZONE).isoformat(),code,flush=True)
                    except Exception as exc:
                        code=diagnostics.error_code(exc)
                        print(dt.datetime.now(writer.ZONE).isoformat(),'Prüfung offen:',code,flush=True)
            try:
                ended_ms=int(time.time()*1000)
                rows=result.get('profileEvidence') if code=='observation-committed' and isinstance(result,dict) else None
                try:
                    diagnostics.record(writer.ROOT,started_ms,ended_ms,code,rows)
                except ValueError:
                    if rows is None: raise
                    # Preserve the observed cycle even when optional profile
                    # evidence is incomplete; never invent category/source time.
                    diagnostics.record(writer.ROOT,started_ms,ended_ms,code)
                    print('Lokaler Profilnachweis nicht gespeichert.',flush=True)
            except (sqlite3.Error,OSError,ValueError):
                print('Lokale Diagnose nicht gespeichert.',flush=True)
            time.sleep(30-time.time()%30)


if __name__=='__main__':
    main()
