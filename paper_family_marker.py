"""Bounded natural paper-family diagnostics; never SQL, state or trade changes."""
import contextlib
import os
import re
import threading
import time
import uuid

MAX_BATCHES = 12
MAX_WINDOW_SECONDS = 900
FAMILIES = ("independent-intraday", "confirmed-scenario")


def _deadline(value, now):
    try:
        end = int(value)
        return end if now < end <= now + MAX_WINDOW_SECONDS else 0
    except (ValueError, TypeError, OverflowError):
        return 0


class Capture:
    def __init__(self, deadline, revision, *, wall=time.time, mono=time.monotonic,
                 emit=print):
        self.wall, self.mono, self.emit = wall, mono, emit
        now = wall()
        self.deadline = _deadline(deadline, now)
        self.monotone_deadline = mono() + max(0, self.deadline - now)
        self.revision = revision if re.fullmatch("[0-9a-f]{40}", revision or "") else "unknown"
        self.remaining = MAX_BATCHES
        self.lock = threading.Lock()

    def batch(self):
        return Batch(self)

    def reserve(self):
        if self.deadline:
            with self.lock:
                if (self.remaining and self.wall() < self.deadline
                        and self.mono() < self.monotone_deadline):
                    self.remaining -= 1
                    return True
        return False


class Batch:
    def __init__(self, capture):
        self.capture = capture
        self.id = None
        self.pending = []
        self.started = set()

    def __enter__(self):
        return self

    def _mark(self, family, run, started, phase):
        # Never allow diagnostics to roll back, block on remote I/O, or change
        # the result of an already executed transaction.
        try:
            at = int(self.capture.wall()*1000)
            elapsed = max(0, int((self.capture.mono()-started)*1000))
            self.capture.emit(
                "BOB_PAPER_FAMILY_V1 batch=%s run=%s family=%s phase=%s "
                "at_ms=%d elapsed_ms=%d revision=%s session=unknown"
                % (self.id, run, family, phase, at, elapsed, self.capture.revision),
                flush=True)
        except Exception:
            pass

    @contextlib.contextmanager
    def family(self, family):
        if family not in FAMILIES or family in self.started:
            yield
            return
        if self.id is None:
            if not self.capture.reserve():
                yield
                return
            self.id = uuid.uuid4().hex
        self.started.add(family)
        run, started = uuid.uuid4().hex, self.capture.mono()
        self._mark(family, run, started, "begin")
        try:
            yield
        except BaseException:
            self._mark(family, run, started, "rolled-back-or-unknown")
            raise
        else:
            # This can be a SAVEPOINT release, not a durable commit.
            self._mark(family, run, started, "tick-returned")
            self.pending.append((family, run, started))

    def __exit__(self, exc_type, exc, tb):
        # This context MUST surround the actual database context. Its exit
        # happens after that context's commit/rollback, not after a savepoint.
        phase = "outer-commit-confirmed" if exc_type is None else "rolled-back-or-unknown"
        for family, run, started in self.pending:
            self._mark(family, run, started, phase)
        self.pending.clear()
        return False


# Default OFF. One explicitly bounded diagnostic window, max 12 batches per
# process. No new timers, storage, queries, network requests, or raw PIDs.
_capture = Capture(os.environ.get("BOB_PAPER_MARKER_UNTIL_UTC"),
                   os.environ.get("RENDER_GIT_COMMIT", ""))


def batch():
    return _capture.batch()
