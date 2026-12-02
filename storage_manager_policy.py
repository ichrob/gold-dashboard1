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
