"""Opt-in private storage-health preview, no periodic worker or writes."""
import os
import threading
import time

from cumulative_intraday_report_preview import preview

FLAG = "BOB_CUMULATIVE_REPORT_PREVIEW"
_LOCK = threading.Lock()
_RUNNING = False
_NEXT = 0.0
_CACHE = None


def _connect():
    import psycopg
    return psycopg.connect(os.environ["DATABASE_URL"], autocommit=True,
        connect_timeout=3, application_name="bob_cumulative_preview",
        options="-c default_transaction_read_only=on -c statement_timeout=2000 -c lock_timeout=200")


def _sample():
    from ocr_workload_priority import try_maintenance_slot
    from gold_research_preflight import headroom
    with try_maintenance_slot() as admitted:
        if not admitted:
            return {"status":"deferred-workload","readOnly":True}
        if not headroom()["allowed"]:
            return {"status":"deferred-memory","readOnly":True}
        with _connect() as conn:
            result=preview(conn)
        return dict(result, observedAtMs=int(time.time()*1000))


def _worker():
    global _RUNNING, _CACHE, _NEXT
    try:
        result=_sample()
    except Exception:
        result={"status":"unavailable","readOnly":True}
    finally:
        with _LOCK:
            _CACHE=result
            _NEXT=time.monotonic()+(60 if result["status"] in
                ("deferred-workload","deferred-memory") else 6*3600)
            _RUNNING=False


def request_preview():
    """Only called by the existing authenticated storage-health report."""
    global _RUNNING
    if os.getenv(FLAG)!="1":
        return {"status":"disabled","readOnly":True}
    if not os.getenv("DATABASE_URL"):
        return {"status":"unconfigured","readOnly":True}
    with _LOCK:
        if _RUNNING:
            return {"status":"busy","readOnly":True}
        if _CACHE is not None and time.monotonic()<_NEXT:
            return dict(_CACHE)
        _RUNNING=True
        try:
            threading.Thread(target=_worker,name="bob-cumulative-preview",daemon=True).start()
        except Exception:
            _RUNNING=False
            return {"status":"unavailable","readOnly":True}
    return {"status":"busy","readOnly":True}
