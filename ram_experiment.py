"""Evaluate existing minute observations offline: python ram_experiment.py < trials.json.

Each trial describes one verified historical job pause and its natural return.
Its three windows contain minute rows [unix_seconds, memory_bytes, limit_bytes].
The evidence fields and context keys come from the operator's joined deployment,
job, workload and health observations. Unknown inputs withhold interpretation.
No network, production actions, or generated samples.
"""
import datetime as dt
import json
import math
import statistics
import sys


PHASES = ("baseline", "paused", "returned")
CONTEXT = ("instance", "revision", "market_band", "cpu_band",
           "connection_band", "concurrent_jobs")
EVIDENCE = ("job_stopped", "job_returned", "queue_preserved", "live_healthy")


def render_minutes(payload, start, end):
    """Join existing Render series on exact UTC minute boundaries in [start,end)."""
    if type(start) is not int or type(end) is not int or start % 60 or end % 60 or end <= start:
        raise ValueError("invalid minute window")
    names = ("memory_usage", "memory_limit", "active_connections", "cpu_usage")
    metrics = {}
    for metric in payload["metrics"]:
        name = metric["type"]
        if name not in names:
            continue
        series = metric["data"]
        if name in metrics or len(series) != 1:
            raise ValueError("ambiguous Render series: " + name)
        points = {}
        for sample in series[0]["values"]:
            stamp = dt.datetime.fromisoformat(sample["timestamp"].replace("Z", "+00:00"))
            if stamp.tzinfo is None or stamp.second or stamp.microsecond:
                raise ValueError("invalid minute timestamp")
            t = int(stamp.timestamp())
            if not start <= t < end:
                continue
            v = sample["value"]
            if t in points or type(v) not in (int, float) or not math.isfinite(v) or v < 0:
                raise ValueError("duplicate or invalid Render sample")
            if name == "memory_limit" and not v or name == "active_connections" and v != int(v):
                raise ValueError("invalid limit or connection count")
            points[t] = v
        metrics[name] = points
    rows, missing = [], []
    for t in range(start, end, 60):
        if all(t in metrics.get(k, {}) for k in names):
            rows.append([t] + [metrics[k][t] for k in names])
        else:
            missing.append(t)
    return {"columns": ["unix_seconds", *names], "minutes": rows, "missing_minutes": missing}


def window_summary(rows):
    if not isinstance(rows, list) or len(rows) < 30:
        raise ValueError("need at least 30 full minutes per phase")
    times, percentages, limits = [], [], set()
    for row in rows:
        if not isinstance(row, list) or len(row) != 3:
            raise ValueError("expected timestamp, usage and limit")
        timestamp, used, limit = row
        if type(timestamp) is not int or timestamp % 60:
            raise ValueError("invalid minute timestamp")
        if any(type(x) not in (int, float) or not math.isfinite(x)
               for x in (used, limit)) or used < 0 or limit <= 0:
            raise ValueError("invalid usage or limit")
        if times and timestamp != times[-1] + 60:
            raise ValueError("gap, duplicate or unordered minute")
        times.append(timestamp)
        limits.add(limit)
        percentages.append(used / limit * 100)
    if len(limits) != 1:
        raise ValueError("limit changed")
    median = statistics.median(percentages)
    p10 = statistics.quantiles(percentages, n=10, method="inclusive")[0]
    return dict(start=times[0], end=times[-1], limit=limits.pop(), count=len(rows),
                p10=p10, median=median, mad=statistics.median(abs(x-median) for x in percentages),
                peak=max(percentages), above80=sum(x > 80 for x in percentages),
                in_target=sum(40 <= x <= 60 for x in percentages))


def evaluate(trials):
    accepted, gaps = [], []
    if not isinstance(trials, list):
        raise ValueError("expected a list of trials")
    job, prior_end = None, None
    for i, trial in enumerate(trials):
        try:
            if not isinstance(trial, dict) or not isinstance(trial.get("job"), str) or not trial["job"].strip():
                raise ValueError("missing job identity")
            if job is not None and trial["job"] != job:
                raise ValueError("different job")
            for key in EVIDENCE:
                if trial.get(key) is not True:
                    raise ValueError("missing evidence: " + key)
            windows, contexts = [], []
            for phase in PHASES:
                block = trial[phase]
                if not isinstance(block, dict):
                    raise ValueError("missing phase observations")
                context = tuple(block.get(k) for k in CONTEXT)
                if any(not isinstance(x, str) or x.strip().lower() in ("", "unknown", "unavailable")
                       for x in context):
                    raise ValueError("incomplete phase context")
                contexts.append(context)
                windows.append(window_summary(block["minutes"]))
            base, paused, returned = windows
            if len(set(contexts)) != 1 or len({(w["limit"], w["count"]) for w in windows}) != 1:
                raise ValueError("unmatched contexts, lengths or limits")
            if (prior_end is not None and base["start"] <= prior_end or
                    base["end"] >= paused["start"] or paused["end"] >= returned["start"]):
                raise ValueError("overlapping or unordered observation windows")
            job, prior_end = trial["job"], returned["end"]
            reduction = base["median"] - paused["median"]
            rebound = returned["median"] - paused["median"]
            noise = max(w["mad"] for w in windows)
            accepted.append(dict(windows=dict(zip(PHASES, windows)), reduction_pp=reduction,
                                 rebound_pp=rebound, above_observed_noise=min(reduction, rebound) > noise))
        except (ValueError, KeyError) as exc:
            gaps.append(dict(trial=i, reason=str(exc)))
    if gaps or len(accepted) < 2:
        verdict = "insufficient-evidence"
    elif all(t["above_observed_noise"] for t in accepted):
        verdict = "repeatable-association-review-confounders"
    else:
        verdict = "consistent-reversible-reduction-not-demonstrated"
    return dict(job=job, verdict=verdict, accepted=accepted, missing=gaps)



def forecast(rows, now):
    """Passive warning from exactly 30 consecutive complete UTC minutes.

    A heuristic, not a probability, a host-memory attribution or a release gate.
    now is the actual observation time in Unix seconds; stale data fails closed.
    The trend uses two disjoint ten-minute medians, 20 minutes apart.
    """
    unknown = {"status": "unknown", "scope": "passive-trend-not-causality"}
    if type(now) is not int or not isinstance(rows, list) or len(rows) != 30:
        return dict(unknown, reason="need-30-complete-minutes-and-observation-time")
    try:
        summary = window_summary(rows)
    except (ValueError, TypeError, OverflowError, statistics.StatisticsError):
        return dict(unknown, reason="invalid-window")
    age = now - summary["end"]
    if age < 60 or age > 180:
        return dict(unknown, reason="incomplete-or-stale-window", ageSeconds=age)
    percentages = [100 * (used / limit) for _, used, limit in rows]
    if not all(math.isfinite(p) for p in percentages):
        return dict(unknown, reason="nonfinite-percentage")
    early = statistics.median(percentages[:10])
    recent = statistics.median(percentages[-10:])
    slope = (recent - early) / 20
    latest = percentages[-1]
    # A falling trend never suppresses an already measured threshold breach.
    crossing = (80 - max(latest, recent)) / slope if slope > 0 and max(latest, recent) < 80 else None
    if latest >= 80:
        status = "at-or-above-80"
    elif recent >= 80:
        status = "recently-high"
    elif crossing is not None and crossing <= 60:
        status = "trend-warning"
    else:
        status = "no-trend-warning"
    return dict(status=status, scope=unknown["scope"], latestPct=latest,
                recentMedianPct=recent, slopePpPerMinute=slope, ageSeconds=age,
                observedPeakPct=summary["peak"], minutesAbove80=summary["above80"],
                estimatedMinutesTo80=round(crossing, 1) if crossing is not None and crossing <= 60 else None,
                action="review-existing-load-and-reserve" if status != "no-trend-warning" else "continue-observation",
                automaticProductionChange=False)



def backtest(rows):
    """Compare passive warning rules on saved minute observations only.

    Each horizon requires an intact history and future, with constant limit.
    Already-high windows are excluded from early-warning quality. Overlapping
    windows are not independent; this is descriptive, not a release decision.
    The near-limit comparator is experimental and never changes live behavior.
    """
    if not isinstance(rows, list) or len(rows) > 10080:
        raise ValueError("expected at most seven days of minute rows")
    previous = None
    for row in rows:
        if (not isinstance(row, list) or len(row) != 3 or
                type(row[0]) is not int or row[0] % 60 or
                (previous is not None and row[0] <= previous) or
                any(type(v) not in (int, float) or not math.isfinite(v) for v in row[1:]) or
                row[1] < 0 or row[2] <= 0 or not math.isfinite(row[1] / row[2] * 100)):
            raise ValueError("invalid or unordered observation")
        previous = row[0]
    horizons = {h: {rule: dict(tp=0, fp=0, tn=0, fn=0)
                    for rule in ("trend", "trend_or_near_limit")}
                for h in (15, 30, 60)}
    incomplete_history = already_high = 0
    incomplete_future = dict.fromkeys(horizons, 0)
    for i in range(29, len(rows)):
        history = rows[i-29:i+1]
        result = forecast(history, history[-1][0] + 60)
        if result["status"] == "unknown":
            incomplete_history += 1
            continue
        if result["status"] in ("at-or-above-80", "recently-high"):
            already_high += 1
            continue
        current = result["latestPct"]
        recent = result["recentMedianPct"]
        slope = result["slopePpPerMinute"]
        for h, rules in horizons.items():
            future = rows[i+1:i+h+1]
            if (len(future) != h or future[-1][0] != history[-1][0] + h*60 or
                    any(row[2] != history[-1][2] for row in future)):
                incomplete_future[h] += 1
                continue
            hit = any(row[1] / row[2] * 100 >= 80 for row in future)
            trend = slope > 0 and (80 - max(current, recent)) / slope <= h
            near = max(current, recent) >= 75
            for rule, predicted in (("trend", trend),
                                    ("trend_or_near_limit", trend or near)):
                rules[rule][("tp" if hit else "fp") if predicted else
                            ("fn" if hit else "tn")] += 1
    return dict(scope="retrospective-overlapping-windows-not-live-validation",
                observations=len(rows), horizons=horizons,
                incompleteHistory=incomplete_history, alreadyHigh=already_high,
                incompleteFuture=incomplete_future, candidateThresholdPct=75,
                automaticProductionChange=False)




def episode_backtest(payload):
    """Score warning *starts* and threshold crossings on disjoint time periods.

    Fixed 60-minute horizon. A long continuous warning counts once, at its
    start; it is not credited for every minute. Each breach onset is counted
    once. Only fully observed history/future at a constant limit is eligible.
    A chronological split is supplied before evaluation; no fitting occurs.
    This is offline validation, not a production alarm or physical diagnosis.
    """
    if not isinstance(payload, dict) or type(payload.get("split")) is not int or payload["split"] % 60:
        raise ValueError("require UTC minute split")
    rows = payload.get("minutes")
    # Reuse strict schema and order validation without changing old backtest.
    if not isinstance(rows, list) or len(rows) > 10080:
        raise ValueError("expected at most seven days of minute rows")
    prev = None
    for row in rows:
        if (not isinstance(row, list) or len(row) != 3 or type(row[0]) is not int or
                row[0] % 60 or (prev is not None and row[0] <= prev) or
                any(type(v) not in (int, float) or not math.isfinite(v) for v in row[1:]) or
                row[1] < 0 or row[2] <= 0 or not math.isfinite(row[1] / row[2] * 100)):
            raise ValueError("invalid or unordered observation")
        prev = row[0]
    split = payload["split"]
    if not rows or not rows[0][0] < split <= rows[-1][0]:
        raise ValueError("split must separate observed periods")

    def period(data):
        segments = []
        for row in data:
            if (not segments or row[0] != segments[-1][-1][0]+60 or
                    row[2] != segments[-1][-1][2]):
                segments.append([])
            segments[-1].append(row)
        rules = {name: dict(warnings=0, timelyWarnings=0, falseWarnings=0,
                            detectedBreaches=0, missedBreaches=0)
                 for name in ("trend", "trend_or_near_limit")}
        eligible = breaches = censored = 0
        for seg in segments:
            values = [100 * (r[1] / r[2]) for r in seg]
            onsets = {i for i in range(1, len(seg)) if values[i] >= 80 > values[i-1]}
            # To call an onset scorable, all 60 possible lead minutes must
            # have complete 30-min history and 60-min future in this period.
            # Do not count a high already present at a segment's start.
            scorable = {i for i in onsets if i >= 89 and i+59 < len(seg)}
            breaches += len(scorable)
            censored += len(onsets - scorable) + int(bool(values and values[0] >= 80))
            starts = {name: [] for name in rules}
            previous = dict.fromkeys(rules, False)
            for i in range(29, len(seg)-60):
                result = forecast(seg[i-29:i+1], seg[i][0]+60)
                # Exclude the post-breach recovery history from early-warning
                # scoring, rather than counting a stale high median as a new alarm.
                if (result["status"] in ("unknown", "at-or-above-80", "recently-high") or
                        any(v >= 80 for v in values[i-29:i+1])):
                    previous = dict.fromkeys(rules, False)
                    continue
                eligible += 1
                trend = result["status"] == "trend-warning"
                near = max(result["latestPct"], result["recentMedianPct"]) >= 75
                for name, predicted in (("trend", trend), ("trend_or_near_limit", trend or near)):
                    if predicted and not previous[name]:
                        starts[name].append(i)
                    previous[name] = predicted
            for name, times in starts.items():
                found = set()
                for i in times:
                    hits = [j for j in onsets if i < j <= i+60]
                    rules[name]["warnings"] += 1
                    rules[name]["timelyWarnings" if hits else "falseWarnings"] += 1
                    found.update(hits)
                rules[name]["detectedBreaches"] += len(found & scorable)
                rules[name]["missedBreaches"] += len(scorable - found)
        for r in rules.values():
            r["falseWarningFraction"] = (r["falseWarnings"]/r["warnings"] if r["warnings"] else None)
            r["breachRecall"] = (r["detectedBreaches"]/breaches if breaches else None)
        return dict(observations=len(data), segments=len(segments), eligibleMinutes=eligible,
                    scorableBreaches=breaches, censoredBreaches=censored, rules=rules)
    return dict(scope="chronological-offline-warning-starts-not-live-validation",
                split=split, horizonMinutes=60, candidateThresholdPct=75,
                earlier=period([r for r in rows if r[0] < split]),
                later=period([r for r in rows if r[0] >= split]),
                automaticProductionChange=False)


def pressure_evidence(samples, definition):
    """Use only co-timed, same-epoch cgroup counters; never infer pressure from RAM usage."""
    counters = ("psi_some_total_us", "psi_full_total_us", "events_high",
                "events_max", "events_oom", "events_oom_kill", "pgscan",
                "pgsteal", "workingset_refault_file")
    gauges = ("file_dirty", "file_writeback", "kernel")
    common = dict(scope="observed-cgroup-pressure-not-causal", causalProof=False,
                  automaticProductionChange=False)
    if definition != "cgroup-v2-memory.current":
        return dict(common, status="unknown", reason="metric-definition-unverified")
    def valid(value):
        return type(value) is int and value >= 0
    def interval(a, b):
        elapsed = b["timestamp"] - a["timestamp"]
        epoch = a.get("pressure_epoch")
        same_epoch = (isinstance(epoch, str) and
                      epoch.strip().lower() not in ("", "unknown", "unavailable") and
                      epoch == b.get("pressure_epoch"))
        deltas = {}
        for k in counters:
            x, y = a.get(k), b.get(k)
            deltas[k] = y-x if same_epoch and valid(x) and valid(y) and y >= x else None
        some, full = deltas["psi_some_total_us"], deltas["psi_full_total_us"]
        if ((some is not None and some > elapsed*1000000) or
                (full is not None and full > elapsed*1000000) or
                (some is not None and full is not None and full > some)):
            deltas["psi_some_total_us"] = deltas["psi_full_total_us"] = None
        pressure = [deltas[k] for k in counters[:6]]
        status = ("observed-stall-or-memory-event" if any(x is not None and x > 0 for x in pressure)
                  else "no-increase-in-observed-pressure-counters" if all(x == 0 for x in pressure)
                  else "unknown")
        return dict(status=status, elapsedSeconds=elapsed, sameCounterEpoch=same_epoch,
                    counterDelta=deltas,
                    psiStallPct={k: deltas[k]/(elapsed*10000) if deltas[k] is not None else None
                                 for k in counters[:2]},
                    gaugeDeltaBytes={k: b[k]-a[k] if valid(a.get(k)) and valid(b.get(k)) else None
                                     for k in gauges})
    drop, rebound = interval(samples[0], samples[1]), interval(samples[1], samples[2])
    return dict(common, status="partial-or-observed" if any(
        x["status"] != "unknown" or any(v is not None for v in x["counterDelta"].values())
        or any(v is not None for v in x["gaugeDeltaBytes"].values())
        for x in (drop, rebound)) else "unknown", drop=drop, rebound=rebound)


def cache_episode(payload):
    """Compare existing exact host observations; no physical attribution from totals.
    Input: source, definition, instance and high/low/rebound snapshots. Each
    snapshot has timestamp (epoch seconds), instance, usage_bytes, limit_bytes
    and optional cgroup-v2 file, shmem, anon, inactive_file (all bytes).
    The caller must verify all components refer to the same sample and instance.
    """
    unknown = dict(status="unknown", automaticProductionChange=False)
    if not isinstance(payload, dict):
        return dict(unknown, reason="missing-payload")
    source, definition, instance = (payload.get(k) for k in ("source", "definition", "instance"))
    if (source not in ("render-provider", "isolated-cgroup") or
            definition not in ("cgroup-v2-memory.current", "provider-total-unspecified") or
            not isinstance(instance, str) or instance.strip().lower() in ("", "unknown")):
        return dict(unknown, reason="missing-provenance")
    phases = ("high", "low", "rebound")
    samples = [payload.get(p) for p in phases]
    fields = ("file", "shmem", "anon", "inactive_file")
    for s in samples:
        if (not isinstance(s, dict) or s.get("instance") != instance or
                any(type(s.get(k)) is not int for k in ("timestamp", "usage_bytes", "limit_bytes")) or
                s["limit_bytes"] <= 0 or s["usage_bytes"] < 0):
            return dict(unknown, reason="invalid-sample")
        if any(s.get(k) is not None and (type(s[k]) is not int or s[k] < 0) for k in fields):
            return dict(unknown, reason="invalid-component")
        if s.get("file") is not None and any(s.get(k) is not None and s[k] > s["file"]
                                            for k in ("shmem", "inactive_file")):
            return dict(unknown, reason="inconsistent-file-components")
    high, low, rebound = samples
    if (not high["timestamp"] < low["timestamp"] < rebound["timestamp"] or
            len({s["limit_bytes"] for s in samples}) != 1):
        return dict(unknown, reason="unordered-or-limit-change")
    if not low["usage_bytes"] < min(high["usage_bytes"], rebound["usage_bytes"]):
        return dict(unknown, reason="no-drop-and-rebound")
    values = []
    for s in samples:
        v = {"usage_bytes": s["usage_bytes"]}
        if definition == "cgroup-v2-memory.current":
            v.update({k: s.get(k) for k in fields})
            v["file_minus_shmem"] = (s["file"] - s["shmem"] if s.get("file") is not None
                                     and s.get("shmem") is not None else None)
        values.append(v)
    def delta(a, b):
        return {k: b[k] - a[k] if a[k] is not None and b[k] is not None else None for k in a}
    drop, recovery = delta(values[0], values[1]), delta(values[1], values[2])
    aligned = all(v.get("file_minus_shmem") is not None for v in values)
    association = aligned and drop["file_minus_shmem"] < 0 and recovery["file_minus_shmem"] > 0
    return dict(status=("file-component-co-movement" if association else
                        "file-component-not-demonstrated" if aligned else "physical-components-unknown"),
                scope=source, definition=definition, instance=instance,
                timestamps=dict(zip(phases, [s["timestamp"] for s in samples])),
                components=dict(zip(phases, values)), dropDeltaBytes=drop,
                reboundDeltaBytes=recovery, limitBytes=high["limit_bytes"],
                fullPhysicalPartitionProven=False, reclaimableBytes=None,
                pressureEvidence=pressure_evidence(samples, definition),
                automaticProductionChange=False)




def cache_policy(rows, now):
    """Recommend actions using existing minute observations, never execute them.

    Immediate critical alert at >=80%; keep a recovery hold until 15
    consecutive minutes below 75%. Five consecutive minutes above 60%
    prompt investigation; at >=70% review optional background work.
    All observations must be fresh, complete and at one fixed limit.
    These are conservative policy thresholds, not physical memory evidence.
    """
    report = forecast(rows, now)
    common = dict(scope="passive-cache-policy-not-physical-attribution",
                  automaticProductionChange=False, physicalCause="unknown",
                  cacheEvictionAllowed=False, databaseRestartAllowed=False)
    if report["status"] == "unknown":
        return dict(common, status="unknown", reason=report["reason"],
                    action="withhold-changes-check-observation")
    values = [100 * (used / limit) for _, used, limit in rows]
    latest = values[-1]
    recent_breach = any(v >= 80 for v in values)
    # Once a breach has recovered, a subcritical rise cannot reopen its hold.
    # A new breach starts a fresh recovery interval.
    recovered = False
    below_recovery_limit = 0
    for value in values:
        if value >= 80:
            recovered = False
        below_recovery_limit = below_recovery_limit + 1 if value < 75 else 0
        if below_recovery_limit >= 15:
            recovered = True
    if latest >= 80:
        status, action = "critical", "review-reserve-and-optional-background-load"
    elif recent_breach and not recovered:
        status, action = "recovery-hold", "maintain-protection-review-existing-load"
    elif all(v >= 70 for v in values[-5:]):
        status, action = "elevated", "review-reversible-optional-background-reduction"
    elif all(v > 60 for v in values[-5:]):
        status, action = "investigate", "compare-cache-and-process-evidence"
    elif latest > 60:
        status, action = "watch", "continue-observation"
    elif latest < 40:
        status, action = "below-target", "continue-observation"
    else:
        status, action = "target", "continue-observation"
    return dict(common, status=status, action=action, latestPct=latest,
                peakPct=max(values), medianPct=statistics.median(values),
                p95Pct=statistics.quantiles(values, n=20, method="inclusive")[-1],
                minutesAtOrAbove80=sum(v >= 80 for v in values),
                minutesInTarget=sum(40 <= v <= 60 for v in values),
                recoveryConfirmed=recovered if recent_breach else None,
                observationAgeSeconds=report["ageSeconds"],
                trendStatus=report["status"])


def matched_evidence(payload):
    """Compare saved event/control windows, without queries or causal claims.

    Each pair contains event/control blocks with before/after minute triples,
    the same independently observed context, a named hypothesis and source.
    Require full coverage, contiguous windows, a common limit, matched pre-load
    and pre-trend, and disjoint samples across accepted pairs. A negative
    control is essential: common changes are subtracted rather than credited
    to the event. No automatic changes or physical memory attribution.
    """
    context_keys = ("instance", "revision", "market_band", "time_band",
                    "cpu_band", "connection_band", "concurrent_jobs", "metric_definition")
    if not isinstance(payload, dict) or not isinstance(payload.get("pairs"), list):
        raise ValueError("expected pairs object")
    hypothesis = payload.get("hypothesis")
    direction = payload.get("direction")
    if not isinstance(hypothesis, str) or not hypothesis.strip() or direction not in ("increase", "decrease"):
        raise ValueError("require named hypothesis and expected direction")
    if len(payload["pairs"]) > 100:
        raise ValueError("at most 100 pairs")
    accepted, rejected, occupied = [], [], []
    sign = 1 if direction == "increase" else -1

    def block_summary(block):
        if not isinstance(block, dict):
            raise ValueError("missing block")
        ctx = tuple(block.get(k) for k in context_keys)
        if any(not isinstance(v, str) or v.strip().lower() in ("", "unknown", "unavailable")
               for v in ctx):
            raise ValueError("unknown comparison context")
        source = block.get("source")
        if not isinstance(source, str) or source.strip().lower() in ("", "unknown", "unavailable"):
            raise ValueError("missing provenance")
        before, after = block["before"], block["after"]
        if not isinstance(before, list) or not isinstance(after, list) or max(len(before), len(after)) > 360:
            raise ValueError("invalid or excessive window length")
        a, b = window_summary(before), window_summary(after)
        if (a["limit"], a["count"]) != (b["limit"], b["count"]) or a["end"] + 60 != b["start"]:
            raise ValueError("unequal windows or unobserved transition")
        v = [used / limit * 100 for _, used, limit in before]
        if not all(math.isfinite(x) for x in v + [b["median"], b["mad"], b["peak"]]):
            raise ValueError("nonfinite percentage")
        n = len(v) // 3
        trend = statistics.median(v[-n:]) - statistics.median(v[:n])
        return ctx, source, a, b, trend

    for i, pair in enumerate(payload["pairs"]):
        try:
            if not isinstance(pair, dict):
                raise ValueError("invalid pair")
            if pair.get("event_observed") is not True or pair.get("control_event_absent") is not True:
                raise ValueError("unverified event or negative control")
            ectx, es, eb, ea, et = block_summary(pair["event"])
            cctx, cs, cb, ca, ct = block_summary(pair["control"])
            if ectx != cctx or (eb["limit"], eb["count"]) != (cb["limit"], cb["count"]):
                raise ValueError("unmatched context, limit or duration")
            # Fixed conservative matching tolerance, in percentage points.
            if abs(eb["median"] - cb["median"]) > 5 or abs(et - ct) > 3:
                raise ValueError("unmatched pre-load or pre-trend")
            spans = [(eb["start"], ea["end"]), (cb["start"], ca["end"])]
            if (max(spans[0][0], spans[1][0]) <= min(spans[0][1], spans[1][1]) or
                    any(max(a, c) <= min(b, d) for a, b in spans for c, d in occupied)):
                raise ValueError("overlapping or reused observations")
            event_change = ea["median"] - eb["median"]
            control_change = ca["median"] - cb["median"]
            adjusted = event_change - control_change
            noise = max(eb["mad"], ea["mad"], cb["mad"], ca["mad"], 1.0)
            accepted.append(dict(pair=i, sources=[es, cs], windows=dict(
                eventBefore=eb, eventAfter=ea, controlBefore=cb, controlAfter=ca),
                eventChangePp=event_change, controlChangePp=control_change,
                adjustedChangePp=adjusted, noiseFloorPp=noise,
                preTrendDifferencePp=et-ct, supportsDirection=sign*adjusted > noise,
                contradictsDirection=sign*adjusted < -noise))
            occupied.extend(spans)
        except (ValueError, KeyError, TypeError, OverflowError, statistics.StatisticsError) as exc:
            rejected.append(dict(pair=i, reason=str(exc)))
    support = sum(p["supportsDirection"] for p in accepted)
    contrary = sum(p["contradictsDirection"] for p in accepted)
    if len(accepted) < 2 or rejected:
        status = "insufficient-evidence"
    elif support == len(accepted):
        status = "repeatable-adjusted-association"
    elif contrary == len(accepted):
        status = "expected-direction-contradicted-in-observed-windows"
    else:
        status = "mixed-or-no-clear-adjusted-association"
    return dict(hypothesis=hypothesis, direction=direction, status=status,
                scope="passive-matched-observations-not-causality",
                accepted=accepted, rejected=rejected, supportingPairs=support,
                contraryPairs=contrary, causalProof=False, physicalCause="unknown",
                automaticProductionChange=False)




def stability_report(rows):
    """V23: quantify observed stability and excess, not host pressure.

    Each original row is [UTC seconds, bytes used, limit, instance, epoch,
    revision]. Context identifiers must be independently verified by caller.
    Reject incomplete/mixed windows; no interpolation or production action.
    """
    unknown = dict(status="unknown", scope="observed-minute-samples",
                   automaticProductionChange=False)
    if not isinstance(rows, list) or not 1 <= len(rows) <= 10080:
        return dict(unknown, reason="invalid-window")
    values = []
    previous = None
    context = None
    for row in rows:
        if not isinstance(row, list) or len(row) != 6:
            return dict(unknown, reason="invalid-row")
        t, used, limit, instance, epoch, revision = row
        if (type(t) is not int or t % 60 or
                any(type(x) not in (int, float) or not math.isfinite(x)
                    for x in (used, limit)) or used < 0 or limit <= 0):
            return dict(unknown, reason="invalid-measurement")
        if any(not isinstance(x, str) or x.strip().lower() in
               ("", "unknown", "unavailable", "none", "unverified")
               for x in (instance, epoch, revision)):
            return dict(unknown, reason="unverified-context")
        current = (limit, instance, epoch, revision)
        if context is not None and current != context:
            return dict(unknown, reason="context-changed")
        if previous is not None and t != previous + 60:
            return dict(unknown, reason="gap-duplicate-or-order")
        pct = used / limit * 100
        if not math.isfinite(pct):
            return dict(unknown, reason="invalid-percentage")
        values.append(pct)
        previous, context = t, current
    under = target = longest_under = longest_target = 0
    for pct in values:
        under = under + 1 if pct < 80 else 0
        target = target + 1 if 40 <= pct <= 60 else 0
        longest_under = max(longest_under, under)
        longest_target = max(longest_target, target)
    return dict(status="observed", scope="observed-minute-samples",
                count=len(values), above80=sum(p > 80 for p in values),
                inTarget=sum(40 <= p <= 60 for p in values),
                excessPpMinutes=math.fsum(max(0, p-80) for p in values),
                longestUnder80=longest_under, currentUnder80=under,
                longestInTarget=longest_target, currentInTarget=target,
                under80ObservedMinutes={str(n): under >= n for n in (15, 30, 60)},
                targetObservedMinutes={str(n): target >= n for n in (15, 30, 60)},
                automaticProductionChange=False)



def host_memory_evidence(payload):
    """Evaluate externally supplied, authorized DB-host receipts, never collect them.

    Separate cgroup accounting from process USS (private clean + private dirty).
    Collector provenance/coverage are attestations, not authenticated by this CLI.
    All receipt timestamps must explicitly use Unix seconds; normalize other
    units offline against the provider original before submitting a receipt.
    No SQL, /proc access, network, polling, or inferred private bytes.
    """
    base = dict(scope="provider-db-host-receipts", causalProof=False,
                automaticProductionChange=False)
    def unknown(reason):
        return dict(base, status="unknown", reason=reason)
    def known(v):
        return isinstance(v, str) and v.strip().lower() not in (
            "", "unknown", "unavailable", "unverified", "none")
    def count(v):
        return type(v) is int and 0 <= v <= 2**53-1
    if (not isinstance(payload, dict) or
            payload.get("source") != "render-provider" or
            payload.get("resource") != "dpg-datjno1srm7s738vv500-a" or
            payload.get("definition") != "cgroup-v2-memory.current" or
            payload.get("authorized") is not True or
            not known(payload.get("receipt"))):
        return unknown("provider-provenance-required")
    if payload.get("timestampUnit") != "unix-seconds":
        return unknown("timestamp-unit-unverified")
    samples = payload.get("samples")
    if not isinstance(samples, list) or len(samples) != 3:
        return unknown("need-high-low-rebound")
    rows = []
    context = None
    previous = None
    for s in samples:
        if not isinstance(s, dict) or s.get("coTimed") is not True:
            return unknown("sample-alignment-unverified")
        keys = ("timestamp", "usage_bytes", "limit_bytes", "anon", "file", "shmem", "kernel")
        if not all(count(s.get(k)) for k in keys):
            return unknown("missing-or-invalid-host-component")
        if s["timestamp"] > 253402300799:
            return unknown("timestamp-outside-unix-seconds-range")
        if s["limit_bytes"] == 0 or s["shmem"] > s["file"]:
            return unknown("invalid-host-accounting")
        if not all(known(s.get(k)) for k in ("instance", "epoch")):
            return unknown("instance-or-epoch-unverified")
        ctx = (s["instance"], s["epoch"], s["limit_bytes"])
        if context is not None and ctx != context:
            return unknown("instance-epoch-or-limit-changed")
        if previous is not None and s["timestamp"] <= previous:
            return unknown("unordered-or-duplicate-timestamp")
        parts = dict(fileExcludingShmem=s["file"]-s["shmem"], shmem=s["shmem"],
                     anon=s["anon"], kernel=s["kernel"])
        residual = s["usage_bytes"]-sum(parts.values())
        if abs(residual) > max(1048576, s["usage_bytes"]*0.1):
            return unknown("host-accounting-gap")
        # A separately attested complete PostgreSQL process census, in bytes.
        # Never add private/PSS to the cgroup totals: these can overlap.
        pg = s.get("postgres")
        private = pss = None
        process_status = "missing-or-incomplete-process-receipt"
        if (isinstance(pg, dict) and pg.get("definition") == "smaps_rollup"
                and pg.get("complete") is True and pg.get("coTimed") is True
                and known(pg.get("receipt"))
                and pg.get("timestampUnit") == payload["timestampUnit"]
                and count(pg.get("timestamp")) and pg.get("timestamp") == s["timestamp"]
                and pg.get("resource") == payload["resource"]
                and pg.get("instance") == s["instance"] and pg.get("epoch") == s["epoch"]
                and all(count(pg.get(k)) for k in ("expectedProcesses", "observedProcesses",
                                                   "privateCleanBytes", "privateDirtyBytes", "pssBytes"))
                and pg["expectedProcesses"] == pg["observedProcesses"] > 0):
            candidate = pg["privateCleanBytes"] + pg["privateDirtyBytes"]
            if candidate <= pg["pssBytes"]:
                private, pss = candidate, pg["pssBytes"]
                process_status = "complete-attested-process-receipt"
        rows.append(dict(timestamp=s["timestamp"], usageBytes=s["usage_bytes"],
                         hostComponentsBytes=parts, hostResidualBytes=residual,
                         postgresPrivateBytes=private, postgresPssBytes=pss,
                         processStatus=process_status))
        context, previous = ctx, s["timestamp"]
    if not rows[1]["usageBytes"] < min(rows[0]["usageBytes"], rows[2]["usageBytes"]):
        return unknown("not-drop-and-rebound")
    def delta(i, j):
        a, b = rows[i], rows[j]
        return dict(totalBytes=b["usageBytes"]-a["usageBytes"],
                    hostDeltaBytes={k:b["hostComponentsBytes"][k]-v
                                    for k,v in a["hostComponentsBytes"].items()},
                    postgresPrivateDeltaBytes=(b["postgresPrivateBytes"]-a["postgresPrivateBytes"]
                        if a["postgresPrivateBytes"] is not None and b["postgresPrivateBytes"] is not None
                        else None))
    complete = all(r["postgresPrivateBytes"] is not None for r in rows)
    return dict(base, status="host-and-private-observed" if complete else "host-only",
                timestampUnit=payload["timestampUnit"],
                snapshots=rows, drop=delta(0,1), rebound=delta(1,2),
                notes=["file excluding shmem is not automatically reclaimable disk cache",
                       "anon is not PostgreSQL private memory",
                       "process USS/PSS and cgroup totals must not be added",
                       "receipt provenance requires independent verification"])


if __name__ == "__main__":
    import argparse
    parser = argparse.ArgumentParser(description=__doc__)
    modes = parser.add_mutually_exclusive_group()
    modes.add_argument("--render-window", nargs=2, metavar=("START", "END"), type=int)
    modes.add_argument("--forecast", type=int, metavar="NOW")
    modes.add_argument("--backtest", action="store_true")
    modes.add_argument("--stability-report", action="store_true")
    modes.add_argument("--host-memory-evidence", action="store_true")
    modes.add_argument("--episode-backtest", action="store_true")
    modes.add_argument("--matched-evidence", action="store_true")
    modes.add_argument("--cache-episode", action="store_true")
    modes.add_argument("--cache-policy", type=int, metavar="NOW")
    args = parser.parse_args()
    payload = json.load(sys.stdin)
    if args.host_memory_evidence:
        report = host_memory_evidence(payload)
    elif args.stability_report:
        report = stability_report(payload)
    elif args.episode_backtest:
        report = episode_backtest(payload)
    elif args.matched_evidence:
        report = matched_evidence(payload)
    elif args.cache_episode:
        report = cache_episode(payload)
    elif args.cache_policy is not None:
        report = cache_policy(payload, args.cache_policy)
    elif args.backtest:
        report = backtest(payload)
    elif args.forecast is not None:
        report = forecast(payload, args.forecast)
    else:
        report = render_minutes(payload, *args.render_window) if args.render_window else evaluate(payload)
    print(json.dumps(report, allow_nan=False))
