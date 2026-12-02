"""Pure storage planning; never collects telemetry or authorizes mutations."""
import math

# Resource names encode both provider and metric. No conversion between RAM,
# physical disk, logical DB size, or quota periods is allowed.
RESOURCES = {
    'render_pg_ram': ('bytes', 300, 60, 80),
    'render_disk': ('bytes', 300, 70, 80),
    'aiven_pg_ram': ('bytes', 300, 70, 80),
    'aiven_disk': ('bytes', 300, 70, 80),
    'drive_disk': ('bytes', 300, 70, 80),
    'b2_disk': ('bytes', 300, 70, 80),
    'turso_disk': ('bytes', 300, 70, 80),
    'd1_rows_written': ('rows/utc-day', 300, 30, 60),
    'd1_rows_read': ('rows/utc-day', 300, 30, 60),
}


def _time(value):
    return type(value) in (int, float) and 0 <= value <= 10**11 and math.isfinite(value)


def assess(resources, *, now):
    """Accept normalized, independently verified observations only.

    Unknown/malformed/stale observations are not usable. The output is a plan,
    not a quota guarantee, migration approval, or permission to delete data.
    No I/O, scheduler, credentials, DB calls or writes.
    """
    rows = resources if type(resources) is dict else {}
    result = {}
    for name, (unit, max_age, target, critical) in RESOURCES.items():
        sample = rows.get(name)
        out = dict(status='unverified', usedPct=None, freePct=None,
                   targetUsedPct=target, criticalUsedPct=critical,
                   withinTarget=None, unit=unit)
        result[name] = out
        if type(sample) is not dict or sample.get('verified') is not True:
            continue
        used, limit, observed = (sample.get(k) for k in ('used', 'limit', 'observedAt'))
        if (sample.get('unit') != unit or type(used) is not int
                or type(limit) is not int or not 0 <= used <= 10**16
                or not 0 < limit <= 10**16 or not _time(now) or not _time(observed)):
            out['status'] = 'invalid'
            continue
        if not 0 <= now-observed <= max_age:
            out['status'] = 'stale-or-future'
            continue
        if unit.endswith('/utc-day') and int(observed//86400) != int(now//86400):
            out['status'] = 'wrong-quota-period'
            continue
        status = ('critical' if used*100 >= critical*limit else
                  'above-target' if used*100 > target*limit else 'within-target')
        out.update(status=status, usedPct=round(100*used/limit, 2),
                   freePct=round(100*(limit-used)/limit, 2),
                   withinTarget=used*100 <= target*limit)
    return dict(resources=result, readOnly=True, planOnly=True,
                mutationAuthorized=False, deletionAuthorized=False,
                physicalBytesFreed=None, paidFallbackAllowed=False)
