"""Process-local wakeups; PostgreSQL remains the durable job store."""
from datetime import datetime, time, timedelta
from threading import Event
from zoneinfo import ZoneInfo

repair_needed = Event()
push_changed = Event()
ZURICH = ZoneInfo("Europe/Zurich")


def next_research_check(now, retry, completed):
    local = now.astimezone(ZURICH)
    if local.weekday() < 5 and local.hour == 20 and not completed:
        return max(0, retry)
    day = local.date()
    if local.hour >= 20:
        day += timedelta(days=1)
    while day.weekday() >= 5:
        day += timedelta(days=1)
    return max(0, datetime.combine(day,time(20),ZURICH).timestamp() - now.timestamp())
