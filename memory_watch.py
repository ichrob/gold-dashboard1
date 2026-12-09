"""Low-overhead memory diagnostics for Bob's Render push service.

Only process counts and memory sizes are logged. Never log subprocess arguments,
environment variables, request payloads, credentials, or market/trade data.
This module intentionally has no third-party dependencies.
"""
import gc
import json
import os
import sys
import threading
import time

_MIB = 1024 * 1024
_CGROUP = "/sys/fs/cgroup"
_WARN_FRACTION = 0.85
# Earlier return of already-free heap pages lowers the sustained baseline.
# At critical pressure allow faster allocator-only reclaim; never force a GC,
# discard live application data, or change market/quote validation.
_RECLAIM_FRACTION = 0.50
_RECLAIM_COOLDOWN_SECONDS = 120
_RECLAIM_CRITICAL_COOLDOWN_SECONDS = 30
_RECLAIM_NO_EFFECT_COOLDOWN_SECONDS = 300


def _text(path):
    try:
        with open(path, encoding="ascii") as stream:
            return stream.read(4096).strip()
    except (OSError, UnicodeError):
        return None


def _number(path):
    value = _text(path)
    if value is None or value == "max":
        return None
    try:
        return int(value)
    except ValueError:
        return None


def _rss(pid):
    status = _text(f"/proc/{pid}/status")
    if not status:
        return None
    for line in status.splitlines():
        if line.startswith("VmRSS:"):
            try:
                return int(line.split()[1]) * 1024  # Linux reports kB.
            except (ValueError, IndexError):
                return None
    return None


def _child_pids(pid):
    """Find direct children of all Python threads, including short-lived Node."""
    children = set()
    try:
        tasks = os.listdir(f"/proc/{pid}/task")
    except OSError:
        return children
    for task in tasks:
        if not task.isdigit():
            continue
        listing = _text(f"/proc/{pid}/task/{task}/children") or ""
        for item in listing.split():
            if item.isdigit():
                children.add(int(item))
    return children


def _mib(value):
    return round(value / _MIB, 1) if value is not None else None


def background_report_pressure():
    """Reserve 20 percent for live work before starting an optional dossier."""
    for current_file, limit_file in (("memory.current", "memory.max"),
                                     ("memory/memory.usage_in_bytes", "memory/memory.limit_in_bytes")):
        current = _number(f"{_CGROUP}/{current_file}")
        limit = _number(f"{_CGROUP}/{limit_file}")
        if current is not None and limit is not None and 0 < limit <= (1 << 55):
            return current * 5 >= limit * 4
    return False


def snapshot():
    """Best-effort cgroup usage and direct-child attribution (not additive PSS)."""
    pid = os.getpid()
    current = _number(f"{_CGROUP}/memory.current")
    limit = _number(f"{_CGROUP}/memory.max")
    peak = _number(f"{_CGROUP}/memory.peak")
    # Older cgroup versions are still useful for baseline diagnostics.
    if current is None:
        current = _number(f"{_CGROUP}/memory/memory.usage_in_bytes")
    if limit is None:
        limit = _number(f"{_CGROUP}/memory/memory.limit_in_bytes")
    if limit is not None and limit > (1 << 55):
        limit = None  # cgroup v1 "unlimited" sentinel, not a real RAM limit.

    parent = _rss(pid)
    total_children = 0
    node = 0
    python = 0
    count = 0
    for child in _child_pids(pid):
        size = _rss(child)
        if size is None:
            continue  # Process already exited; next sample may capture another.
        count += 1
        total_children += size
        comm = (_text(f"/proc/{child}/comm") or "").lower()
        if comm.startswith("node"):
            node += size
        elif comm.startswith("python"):
            python += size
    return {
        "containerMiB": _mib(current),
        "limitMiB": _mib(limit),
        "kernelPeakMiB": _mib(peak),
        "parentMiB": _mib(parent),
        "childrenMiB": _mib(total_children),
        "nodeMiB": _mib(node),
        "pythonChildrenMiB": _mib(python),
        "children": count,
        "threads": threading.active_count(),
        # Cheap process-wide allocation indicators help distinguish rising
        # Python-object pressure from retained native arenas. Counts only;
        # no sampled objects, filenames, request data or secrets.
        "pythonAllocatedBlocks": sys.getallocatedblocks() if hasattr(sys, "getallocatedblocks") else None,
        "gcGenerationCounts": list(gc.get_count()),
    }


def cache_breakdown():
    """Local service cgroup counters only, never the managed database host.

    File includes shmem and inactive_file is a subset of file, not an
    additional amount. Missing or malformed counters stay unknown.
    """
    fields = ("anon", "file", "shmem", "inactive_file", "slab_reclaimable")
    raw = _text(f"{_CGROUP}/memory.stat") or ""
    values = {}
    for line in raw.splitlines():
        parts = line.split()
        if len(parts) == 2 and parts[0] in fields:
            try:
                value = int(parts[1])
                if value >= 0:
                    values[parts[0]] = value
            except ValueError:
                pass
    return {"scope": "local-service-cgroup-v2",
            **{key + "MiB": _mib(values.get(key)) for key in fields}}


def _report(s, high, highest_node, highest_children):
    return "BOB_MEMORY " + json.dumps({
        **s,
        "cacheBreakdown": cache_breakdown(),
        "observedHighMiB": round(high, 1),
        "observedNodeHighMiB": round(highest_node, 1),
        "observedChildrenHighMiB": round(highest_children, 1),
    }, separators=(",", ":"), allow_nan=False)


def release_free_pages():
    """Ask glibc to return already-free pages; never discard live Python data.

    malloc_trim is MT-Safe and examines all arenas on modern glibc.
    Unsupported runtimes simply retain their normal allocator behaviour.
    https://man7.org/linux/man-pages/man3/malloc_trim.3.html
    """
    try:
        import ctypes
        trim = ctypes.CDLL(None).malloc_trim
        trim.argtypes = [ctypes.c_size_t]
        trim.restype = ctypes.c_int
        return bool(trim(0))
    except (ImportError, AttributeError, OSError):
        return None


def reclaim_due(sample, now, last_attempt, last_effect=True):
    used, limit = sample.get('containerMiB'), sample.get('limitMiB')
    parent = sample.get('parentMiB')
    if (used is None or limit is None or limit <= 0
            or parent is None or parent < 128
            or used < _RECLAIM_FRACTION * limit):
        return False
    cooldown = (_RECLAIM_CRITICAL_COOLDOWN_SECONDS
                if used >= _WARN_FRACTION * limit
                else (_RECLAIM_COOLDOWN_SECONDS if last_effect
                      else _RECLAIM_NO_EFFECT_COOLDOWN_SECONDS))
    return now - last_attempt >= cooldown


def watch(interval=0.5, stop=None, emit=print, reclaim=False):
    """Sample short subprocess peaks; throttle logs to protect Render capacity."""
    high = 0.0
    node_high = 0.0
    children_high = 0.0
    last_log = -120.0
    last_reported_high = 0.0
    last_warning = -120.0
    last_reclaim = -120.0
    last_effect = True
    while stop is None or not stop.is_set():
        try:
            sample = snapshot()
            now = time.monotonic()
            if reclaim and reclaim_due(sample, now, last_reclaim, last_effect):
                last_reclaim = now
                started = time.monotonic()
                released = release_free_pages()
                after = snapshot()
                last_effect = released is True
                # A trim result is allocator feedback, not causal evidence of
                # PostgreSQL or even container-wide RAM savings.
                emit('BOB_MEMORY_RECLAIM ' + json.dumps({
                    'supported': released is not None, 'released': released,
                    'beforeParentMiB': sample['parentMiB'],
                    'afterParentMiB': after['parentMiB'],
                    'beforeContainerMiB': sample['containerMiB'],
                    'afterContainerMiB': after['containerMiB'],
                    'durationMs': round((time.monotonic()-started)*1000),
                    'scope': 'already-free-allocator-pages-only',
                    'nextNormalCooldownSeconds': (_RECLAIM_COOLDOWN_SECONDS
                        if last_effect else _RECLAIM_NO_EFFECT_COOLDOWN_SECONDS),
                }, separators=(',', ':'), allow_nan=False), flush=True)
            used = sample["containerMiB"]
            limit = sample["limitMiB"]
            if used is not None:
                high = max(high, used)
            node_high = max(node_high, sample["nodeMiB"] or 0.0)
            children_high = max(children_high, sample["childrenMiB"] or 0.0)
            danger = used is not None and limit is not None and limit > 0 and used >= _WARN_FRACTION * limit
            periodic = now - last_log >= 120
            new_peak = high >= last_reported_high + 32 and now - last_log >= 10
            warn = danger and now - last_warning >= 30
            if periodic or new_peak or warn:
                emit(_report(sample, high, node_high, children_high), flush=True)
                last_log = now
                last_reported_high = high
                if warn:
                    last_warning = now
        except Exception as exc:
            # Diagnostics must never interrupt market analysis or Push.
            if time.monotonic() - last_log >= 120:
                emit("BOB_MEMORY status=unavailable reason=" + type(exc).__name__, flush=True)
                last_log = time.monotonic()
        if stop is None:
            time.sleep(interval)
        elif stop.wait(interval):
            break


def start(reclaim=False):
    threading.Thread(target=watch, kwargs={'reclaim': reclaim},
                     name="bob-memory-watch", daemon=True).start()
