"""Pure research calculation entry point for a future embedded handset runtime.

No broker, database, network, pairing key, scheduler or storage adapter.
The caller owns source validation, archive provenance, resource budgets,
dispatch and persistence. Output is not a completed production receipt.
"""
from datetime import datetime
import gold_research_center as center
import gold_research_forward as forward

MAX_INPUT_BARS = 8400  # Existing external daily archive limit.


def compute(raw, previous, *, now):
    if not isinstance(raw, list) or len(raw) > MAX_INPUT_BARS:
        raise ValueError("bounded daily input required")
    if not isinstance(now, datetime) or now.utcoffset() is None:
        raise ValueError("aware clock required")
    if previous is not None and (
            not isinstance(previous, dict) or
            len(center.canonical(previous)) > center.MAX_REPORT_BYTES):
        raise ValueError("bounded previous report required")
    report = center.run(raw)
    report["forwardReview"] = forward.advance(raw, report, previous, now=now)
    if len(center.canonical(report)) > center.MAX_REPORT_BYTES:
        raise ValueError("research result exceeds bound")
    return report
