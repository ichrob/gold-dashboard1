"""Bound a delayed R2 billing observation without refreshing its source clock.

Offline only. No provider calls or upload permission. A sampled Analytics
estimate alone is never a certified upper bound. An independently audited
month-to-date baseline and a contiguous, conservative account-wide gap
record (including external clients, delayed requests and multipart bytes)
are prerequisites. The existing reservation ledger still adds its own
reservations; deliberate double counting is safe.
"""
from dataclasses import dataclass
from datetime import datetime, timezone

from r2_archive_admission import R2Budget, MAX_AGE, r2_admission


@dataclass(frozen=True)
class CertifiedBaseline:
    period_start: datetime
    period_end: datetime
    through: datetime
    peak_bytes_upper: int
    class_a_upper: int
    class_b_upper: int
    independently_certified: bool


@dataclass(frozen=True)
class AccountGap:
    start: datetime
    through: datetime
    added_bytes_upper: int
    class_a_upper: int
    class_b_upper: int
    all_clients_covered: bool
    standard_only_verified: bool


def reconcile(baseline, gap, now):
    """Return (reason, snapshot); never reinterpret an estimate as a bound.

    Gap bounds must cover *all* usage from baseline.through through the
    admission instant, including possible in-flight usage before the next
    reservation. Reconciliation must be called within the shared admission
    lock by a trusted caller; the flags are evidence inputs, not evidence.
    """
    if not isinstance(baseline, CertifiedBaseline) or not isinstance(gap, AccountGap):
        return "certified-evidence-unavailable", None
    if (baseline.independently_certified is not True
            or gap.all_clients_covered is not True
            or gap.standard_only_verified is not True):
        return "account-coverage-unverified", None
    clocks = (baseline.period_start, baseline.period_end, baseline.through,
              gap.start, gap.through, now)
    if any(not isinstance(t, datetime) or t.utcoffset() is None for t in clocks):
        return "invalid-clock", None
    utc = now.astimezone(timezone.utc)
    start = datetime(utc.year, utc.month, 1, tzinfo=timezone.utc)
    end = datetime(utc.year + (utc.month == 12),
                   1 if utc.month == 12 else utc.month + 1, 1,
                   tzinfo=timezone.utc)
    if (baseline.period_start, baseline.period_end) != (start, end):
        return "billing-period-unverified", None
    if not (start <= baseline.through == gap.start <= gap.through <= now < end):
        return "gap-or-clock-mismatch", None
    if now - gap.through > MAX_AGE:
        return "gap-evidence-stale", None
    # A recent measurement is not proof that the remaining interval is covered.
    # The caller must include all in-flight/reserved usage up to its locked now.
    if gap.through != now:
        return "uncovered-admission-tail", None
    counts = (baseline.peak_bytes_upper, baseline.class_a_upper,
              baseline.class_b_upper, gap.added_bytes_upper,
              gap.class_a_upper, gap.class_b_upper)
    if any(type(n) is not int or n < 0 for n in counts):
        return "invalid-budget", None
    snapshot = R2Budget(
        observed_at=gap.through, period_start=start, period_end=end,
        peak_bytes_upper=counts[0] + counts[3],
        class_a_upper=counts[1] + counts[4],
        class_b_upper=counts[2] + counts[5],
        coverage_verified=True, standard_only_verified=True)
    decision = r2_admission(snapshot, now)
    return (decision, snapshot if decision == "allowed" else None)
