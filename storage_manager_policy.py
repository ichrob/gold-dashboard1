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


# Preference order is a planning decision, not a claim of installed adapters.
# Critical hot data remains with its existing owner; no automatic Render fallback.
_ROUTES = {
    'closed-original': (('b2', ('b2_disk',)), ('drive', ('drive_disk',))),
    'validated-evaluation': (('turso', ('turso_disk',)),),
    'closed-historical-computation': (('aiven', ('aiven_disk', 'aiven_pg_ram')),),
    'closed-journal': (('turso', ('turso_disk',)),),
}


def recommend(data, resources, evidence, *, now):
    """Recommend at most one candidate from existing observations, with no I/O.

    data: explicit class, estimated peak bytes per resource. evidence: per
    provider, verified fresh free-tier cost/transfer budget and reader proof.
    Evidence must be bound to the exact class and peak resource estimates.
    No migration, deletion, credentials, or provider calls are authorized.
    """
    result = dict(status='protected', candidate=None, blocked={},
                  readOnly=True, planOnly=True, mutationAuthorized=False,
                  deletionAuthorized=False, physicalBytesFreed=None,
                  paidFallbackAllowed=False)
    if type(data) is not dict:
        return result
    kind = data.get('class')
    if (type(kind) is not str or kind not in _ROUTES
            or data.get('closed') is not True or data.get('activeDependency') is not False
            or data.get('sourceRetained') is not True):
        return result
    result['status'] = 'no-verified-candidate'
    observations = resources if type(resources) is dict else {}
    proofs = evidence if type(evidence) is dict else {}
    measured = assess(observations, now=now)['resources']
    estimates = data.get('peakBytes')
    if type(estimates) is not dict:
        return result
    for provider, required in _ROUTES[kind]:
        proof = proofs.get(provider)
        if (type(proof) is not dict or proof.get('verified') is not True
                or proof.get('freeTierConfirmed') is not True
                or proof.get('allOperationAndTransferBudgetsConfirmed') is not True
                or proof.get('readerCompatible') is not True
                or proof.get('class') != kind
                or not _time(now) or not _time(proof.get('observedAt'))
                or not 0 <= now-proof['observedAt'] <= 300):
            result['blocked'][provider] = 'missing-current-provider-proof'
            continue
        increments = {key: estimates.get(key) for key in required}
        if (any(type(v) is not int or not 0 < v <= 10**16 for v in increments.values())
                or type(proof.get('peakBytes')) is not dict
                or proof['peakBytes'] != increments
                or any(type(v) is not int for v in proof['peakBytes'].values())):
            result['blocked'][provider] = 'missing-bound-peak-estimate'
            continue
        if any(measured[key]['status'] != 'within-target' for key in required):
            result['blocked'][provider] = 'resource-unavailable-or-above-target'
            continue
        # Compare exact integer quantities, including peak scratch/overlap
        # estimates, against the target reserve. Never round for decisions.
        if any((observations[key]['used'] + increments[key])*100
               > RESOURCES[key][2]*observations[key]['limit'] for key in required):
            result['blocked'][provider] = 'insufficient-peak-reserve'
            continue
        result.update(status='candidate-for-review', candidate=provider)
        break
    return result


# Bounded batch planner. Existing reservations are counted conservatively even
# when already reflected in usage; missing inventory must never mean zero.
_PROVIDER_KEYS = {
    'b2': ('b2_disk',), 'drive': ('drive_disk',),
    'turso': ('turso_disk',), 'aiven': ('aiven_disk', 'aiven_pg_ram'),
}


def _job_key(row):
    import re
    if type(row) is not dict:
        return None
    key, version = row.get('jobId'), row.get('dataVersion')
    if (type(key) is str and re.fullmatch(r'[A-Za-z0-9_-]{1,128}', key)
            and type(version) is str and re.fullmatch(r'[0-9a-f]{64}', version)):
        return key, version
    return None


def plan_batch(jobs, resources, reservation_snapshot, *, now):
    """Plan sequentially against one verified reservation snapshot.

    A candidate only consumes a local planning allowance; this is NOT an
    atomic reservation, a transfer-budget ledger, or execution authorization.
    An external coordinator must independently revalidate all such gates.
    Job IDs and immutable data digests bind each provider proof. Input order
    defines priority. Duplicate or conflicting job IDs are never planned twice.
    """
    result = dict(status='reservation-inventory-unverified', plans=[],
                  readOnly=True, planOnly=True, mutationAuthorized=False,
                  deletionAuthorized=False, physicalBytesFreed=None,
                  paidFallbackAllowed=False, atomicReservationCreated=False,
                  aggregateTransferBudgetVerified=False)
    snap = reservation_snapshot
    if (type(snap) is not dict or snap.get('verified') is not True
            or snap.get('complete') is not True or not _time(now)
            or not _time(snap.get('observedAt'))
            or not 0 <= now-snap['observedAt'] <= 300
            or type(snap.get('reservations')) is not list
            or len(snap['reservations']) > 128):
        return result
    reservations, totals = {}, {}
    for row in snap['reservations']:
        key = _job_key(row)
        if key is None or key[0] in reservations:
            return result
        provider, peak = row.get('provider'), row.get('peakBytes')
        if (type(provider) is not str or provider not in _PROVIDER_KEYS
                or type(peak) is not dict or set(peak) != set(_PROVIDER_KEYS[provider])
                or any(type(v) is not int or not 0 < v <= 10**16 for v in peak.values())):
            return result
        reservations[key[0]] = key[1]
        for resource, value in peak.items():
            totals[resource] = totals.get(resource, 0) + value
    if type(jobs) is not list or len(jobs) > 64:
        result['status'] = 'invalid-job-batch'
        return result
    keys = [_job_key(row) for row in jobs]
    if any(key is None for key in keys):
        result['status'] = 'invalid-job-batch'
        return result
    # Reject a whole conflicting batch rather than making input order decide
    # between different versions of the same job.
    versions = dict(reservations)
    for key, version in keys:
        if key in versions and versions[key] != version:
            result['status'] = 'job-version-conflict'
            return result
        versions[key] = version
    projected = {k: dict(v) for k, v in resources.items()
                 if k in RESOURCES and type(v) is dict} if type(resources) is dict else {}
    # Validate the original observation before adding reservations. A negative
    # or otherwise invalid used counter must not become valid by addition.
    base_assessment = assess(projected, now=now)['resources']
    for resource, value in totals.items():
        row = projected.get(resource)
        if row is not None and base_assessment[resource]['usedPct'] is not None:
            row['used'] += value
    seen = set(reservations)
    result['status'] = 'planned-review-only'
    for index, job in enumerate(jobs):
        key, version = keys[index]
        if key in seen:
            result['plans'].append(dict(index=index, status='already-planned-or-reserved',
                                        candidate=None))
            continue
        seen.add(key)
        evidence = job.get('evidence')
        bound = {p: v for p, v in evidence.items()
                 if type(v) is dict and v.get('jobId') == key
                 and v.get('dataVersion') == version} if type(evidence) is dict else {}
        data = job.get('data')
        plan = recommend(data, projected, bound, now=now)
        provider = plan['candidate']
        if provider is not None:
            for resource in _PROVIDER_KEYS[provider]:
                projected[resource]['used'] += data['peakBytes'][resource]
        result['plans'].append(dict(index=index, status=plan['status'],
                                    candidate=provider, blocked=plan['blocked']))
    return result


def from_storage_snapshot(storage):
    """Reuse existing authenticated provider observations, never collect data.

    The configured Render allocation is a known operator-set value, not the
    logical database size. Other provider capacities must remain unknown
    until dedicated current evidence is available. Historical archive quota
    and SQL health are explicitly not capacity observations.
    """
    from storage_capacity import ALLOCATION_BYTES
    from render_disk_metrics import RESOURCE

    rows = storage if type(storage) is dict else {}
    volume = rows.get('renderVolume')
    resources = {'render_pg_ram': rows.get('renderMemorySample'),
                 'drive_disk': rows.get('archiveDriveQuotaSample')}
    if (type(volume) is dict and volume.get('status') == 'observed'
            and volume.get('source') == 'render-metrics-api'
            and volume.get('resource') == RESOURCE
            and volume.get('scope') == 'volume-usage'
            and volume.get('unit') == 'bytes'
            and type(rows.get('configuredAllocationBytes')) is int
            and rows['configuredAllocationBytes'] == ALLOCATION_BYTES):
        resources['render_disk'] = dict(
            verified=True, unit='bytes', used=volume.get('diskUsage'),
            limit=ALLOCATION_BYTES, observedAt=volume.get('observedAt'))
    return assess(resources, now=rows.get('observedAt'))


def compact_storage_status(storage):
    """Bounded presentation for the existing diagnostic brief, no new queries."""
    assessment = from_storage_snapshot(storage)
    rows = assessment['resources']
    disk = rows['render_disk']
    observed = sum(row['usedPct'] is not None for row in rows.values())
    result = dict(renderDiskStatus=disk['status'], renderDiskUsedPct=disk['usedPct'],
                renderDiskObservedAt=(storage['renderVolume']['observedAt']
                                      if disk['usedPct'] is not None else None),
                observedResources=observed, total=len(rows),
                planOnly=True, mutationAuthorized=False, deletionAuthorized=False)
    for name, field in (('render_pg_ram', 'renderRamUsedPct'), ('drive_disk', 'driveDiskUsedPct')):
        if rows[name]['usedPct'] is not None:
            result[field] = rows[name]['usedPct']
    return result
