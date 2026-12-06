"""User-visible foreground session for the Samsung classic paper writer."""
import datetime as dt
import fcntl
import json
import os
import sys
import time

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
            due=next_check(now)
            if due>now:
                print('Nächster Handelstag',dt.datetime.fromtimestamp(due/1000,writer.ZONE).isoformat(),flush=True)
                time.sleep(max(1,(due-now)/1000))
                continue
            with (writer.ROOT/'writer.lock').open('a') as lock:
                try:
                    fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
                    result=handset.live()
                    print(dt.datetime.now(writer.ZONE).isoformat(),result['status'],flush=True)
                except BlockingIOError: pass
                except Exception as e:
                    print(dt.datetime.now(writer.ZONE).isoformat(),'Prüfung offen:',type(e).__name__,str(e)[:140],flush=True)
            time.sleep(30-time.time()%30)


if __name__=='__main__':
    main()
