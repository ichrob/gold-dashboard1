"""Evaluate existing minute observations offline: python ram_experiment.py < trials.json.

Each trial describes one verified historical job pause and its natural return.
Its three windows contain minute rows [unix_seconds, memory_bytes, limit_bytes].
The evidence fields and context keys come from the operator's joined deployment,
job, workload and health observations. Unknown inputs withhold interpretation.
No network, production actions, or generated samples.
"""
import json
import math
import statistics
import sys


PHASES = ("baseline", "paused", "returned")
CONTEXT = ("instance", "revision", "market_band", "cpu_band",
           "connection_band", "concurrent_jobs")
EVIDENCE = ("job_stopped", "job_returned", "queue_preserved", "live_healthy")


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
    return dict(start=times[0], end=times[-1], limit=limits.pop(), count=len(rows),
                median=median, mad=statistics.median(abs(x-median) for x in percentages),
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


if __name__ == "__main__":
    print(json.dumps(evaluate(json.load(sys.stdin)), allow_nan=False))
