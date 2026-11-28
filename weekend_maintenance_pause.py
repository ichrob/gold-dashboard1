"""Temporary weekend pause for optional historical evaluation workers.

No trading, market, archive, backup, HTTP or DB-access shutdown. Normal
startup remains unchanged unless an operator supplies a short future expiry.
A process restart never extends the absolute deadline.
"""
import os
import re
import threading
import time
from datetime import datetime, timezone
from zoneinfo import ZoneInfo

_MAX_SECONDS = 1800
_ZURICH = ZoneInfo("Europe/Zurich")
_EXPIRY = re.compile(r"[0-9]{1,11}\Z")


def pause_seconds(env, now=None):
    now = time.time() if now is None else now
    raw = env.get("BOB_WEEKEND_MAINTENANCE_UNTIL_UNIX", "")
    if not isinstance(raw, str) or not _EXPIRY.fullmatch(raw):
        return 0
    try:
        current = datetime.fromtimestamp(now, timezone.utc).astimezone(_ZURICH)
        expiry = int(raw)
        end = datetime.fromtimestamp(expiry, timezone.utc).astimezone(_ZURICH)
        delta = expiry - now
        if (current.weekday() < 5 or end.weekday() < 5
                or not 0 < delta <= _MAX_SECONDS):
            return 0
        return delta
    except (ValueError, TypeError, OverflowError, OSError):
        return 0


def start_evaluations(starters, *, env=None, now=None,
                      thread_factory=threading.Thread, wait=time.sleep):
    """Start immediately by default, or delay only the explicitly listed jobs.

    The ordinary start functions still honor their own enable/disable flags.
    No retry or new job is created; each listed starter is called once.
    """
    starters = tuple(starters)
    delay = pause_seconds(os.environ if env is None else env, now)
    if not delay:
        for start in starters:
            start()
        return "normal"

    def resume():
        wait(delay)
        for start in starters:
            try:
                start()
            except Exception as exc:
                # An individual optional worker failure must not prevent the
                # other three from resuming. No raw exception/secret logging.
                print("BOB_WEEKEND_MAINTENANCE resume_error=" +
                      type(exc).__name__, flush=True)
        print("BOB_WEEKEND_MAINTENANCE state=resume-attempted", flush=True)

    try:
        worker = thread_factory(target=resume, name="bob-weekend-maintenance",
                                daemon=True)
        worker.start()
    except Exception:
        for start in starters:
            start()
        return "normal"
    print("BOB_WEEKEND_MAINTENANCE state=paused optional_workers=" +
          str(len(starters)), flush=True)
    return "paused"
