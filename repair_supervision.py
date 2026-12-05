"""Observe the repair loop independently; timestamps never manufacture progress.

The executor switch is deliberately fail-safe.  ``external`` only suppresses
Render-side repair analysis; an empty, misspelled, or otherwise unknown value
keeps the established local path enabled.  Deployment configuration is changed
only after the external GitHub handoff has passed its separate cutover proof.
"""
import os
import threading
import time

_LOCK = threading.Lock()
_STARTED = time.monotonic()
_LAST = None


def configuration(environ=None):
    """Return the non-secret executor mode without silently disabling Render.

    This function performs no provider I/O and never treats an invalid value as
    authorization for an external cutover.
    """
    environ = os.environ if environ is None else environ
    requested = str(environ.get("BOB_REPAIR_SUPERVISION_EXECUTOR", "local") or "local").strip().lower()
    valid = requested in ("local", "external")
    return {
        "executor": requested if valid else "local",
        "requestedExecutor": requested,
        "configurationValid": valid,
        "renderAnalysisEnabled": requested != "external" or not valid,
    }


def render_analysis_enabled(environ=None):
    return configuration(environ)["renderAnalysisEnabled"]


def completed(now=None):
    global _LAST
    with _LOCK:
        _LAST = time.monotonic() if now is None else now


def health(running, now=None, environ=None):
    config = configuration(environ)
    if not config["renderAnalysisEnabled"]:
        return dict(state="external", running=bool(running), lastCompletedAgeSeconds=None, **config)
    now = time.monotonic() if now is None else now
    with _LOCK:
        age = None if _LAST is None else max(0, now-_LAST)
        warmup = now-_STARTED < 150
    state = 'starting' if warmup and age is None else 'stopped' if not running else 'stalled' if age is None or age > 150 else 'ok'
    return dict(state=state, running=bool(running), lastCompletedAgeSeconds=age,
                **config)
