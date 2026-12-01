"""Offline admission policy for the proposed R2 archive integration.

No provider calls, activation, credentials, mutations or deletion. The caller
must hold an account-wide durable reservation lock across check/reservation,
account for all requests (including retries/multipart) and reconcile provider
usage with unreported reservations. This is not a provider billing hard cap.
"""
from dataclasses import dataclass
from datetime import datetime, timedelta

STORAGE_CAP = 9_000_000_000
CLASS_A_CAP = 900_000
CLASS_B_CAP = 9_000_000
MAX_AGE = timedelta(minutes=5)
MAX_PILOT_BYTES = 16 * 1024 * 1024


@dataclass(frozen=True)
class R2Budget:
    observed_at: datetime
    period_start: datetime
    period_end: datetime
    peak_bytes_upper: int
    class_a_upper: int
    class_b_upper: int
    # True only with account-wide coverage, conservative unreported usage,
    # exclusive controlled writers/readers and standard-only billing verified.
    coverage_verified: bool
    standard_only_verified: bool


def r2_admission(snapshot, now, *, added_bytes=0, class_a=0, class_b=0):
    """Return a decision reason; 'allowed' is not an upload or reservation."""
    if not isinstance(snapshot, R2Budget):
        return "usage-unavailable"
    dates = (now, snapshot.observed_at, snapshot.period_start, snapshot.period_end)
    if any(not isinstance(t, datetime) or t.utcoffset() is None for t in dates):
        return "invalid-clock"
    if not (snapshot.period_start <= snapshot.observed_at <= now < snapshot.period_end
            and now - snapshot.observed_at <= MAX_AGE):
        return "usage-stale-or-period-unknown"
    if snapshot.coverage_verified is not True or snapshot.standard_only_verified is not True:
        return "account-coverage-unverified"
    values = (snapshot.peak_bytes_upper, snapshot.class_a_upper, snapshot.class_b_upper,
              added_bytes, class_a, class_b)
    if any(type(x) is not int or x < 0 for x in values):
        return "invalid-budget"
    if added_bytes and not class_a:
        return "write-operations-unreserved"
    if snapshot.peak_bytes_upper + added_bytes > STORAGE_CAP:
        return "storage-cap"
    if snapshot.class_a_upper + class_a > CLASS_A_CAP:
        return "class-a-cap"
    if snapshot.class_b_upper + class_b > CLASS_B_CAP:
        return "class-b-cap"
    return "allowed"


def archive_route(kind, *, finalized=False, evaluation_verified=False,
                  r2_reserved=False, drive_ready=False, aiven_ready=False,
                  payload_bytes=None):
    """Choose a candidate placement, never authorize moving/deleting originals.

    Unknown kinds and unverified originals stay in the existing active path.
    Backup copies require independent destination/recovery proof elsewhere.
    """
    if kind == "independent-backup":
        return "google-drive" if drive_ready is True else "defer-backup"
    if finalized is not True or evaluation_verified is not True:
        return "render"
    if kind == "research-aggregate":
        if (aiven_ready is True and type(payload_bytes) is int
                and 0 < payload_bytes <= MAX_PILOT_BYTES):
            return "aiven-pilot-candidate"
        return "render"
    if kind in ("historical-candles", "closed-simulation-evidence",
                "closed-study-evidence", "reviewed-image", "reviewed-diagnostic"):
        return "r2-candidate" if r2_reserved is True else "render"
    return "render"
