"""Bounded observations from the existing archive ledger for the owner dashboard."""
from datetime import datetime, timezone
from math import floor

from drive_evidence_archive import RESERVE_BYTES
from evidence_archive import MAX_BYTES

# The daily worker checks the maximum upload plus envelope before exporting.
UPLOAD_HEADROOM = RESERVE_BYTES + MAX_BYTES + 2 * 1024 * 1024


def forecast(rows, now):
    """Estimate account-wide net growth from verified preflight observations."""
    points = []
    for stamp, available in rows:
        if (not isinstance(stamp, datetime) or stamp.tzinfo is None or
                not 0 <= (now-stamp).total_seconds() <= 10*86400 or
                type(available) is not int or not 0 <= available <= 10**13):
            continue
        points.append((stamp, available))
    points.sort(reverse=True)
    out = dict(state='insufficient', samples=len(points), daysToGuard=None,
               netBytesPerDay=None, availableBytes=None, receiptAt=None)
    if not points:
        return out
    last, free = points[0]
    out.update(availableBytes=free, receiptAt=last.isoformat())
    if (now-last).total_seconds() > 36*3600:
        return dict(out, state='stale')
    if free < UPLOAD_HEADROOM:
        return dict(out, state='below-upload-headroom', daysToGuard=0)
    first, previous = points[-1]
    days = (last-first).total_seconds()/86400
    if len({stamp.date() for stamp, _ in points}) < 3 or days < 1.8:
        return out
    growth = (previous-free)/days
    out['netBytesPerDay'] = round(growth)
    if growth <= 0:
        return dict(out, state='no-net-growth')
    runway = floor((free-UPLOAD_HEADROOM)/growth)
    return dict(out, daysToGuard=runway, state='reserve-approaching' if runway <= 7 else 'observed')


def quota_history(conn, now=None):
    # Only the last verified folder's receipts. Folder identity stays in SQL.
    rows = conn.execute("""WITH recent AS (
        SELECT updated_at, receipt->'receipt' AS proof FROM bob_archive_attempts
        WHERE status='verified' AND updated_at >= now()-interval '10 days'
        ORDER BY updated_at DESC LIMIT 32)
        SELECT updated_at, proof#>'{driveQuotaBefore,availableBytes}' FROM recent
        WHERE proof->>'driveFolderId' <> '' AND proof->>'driveFolderId' =
        (SELECT proof->>'driveFolderId' FROM recent ORDER BY updated_at DESC LIMIT 1)
        ORDER BY updated_at DESC""").fetchall()
    return forecast(rows, now or datetime.now(timezone.utc))


def dashboard(conn):
    import aiven_health
    import render_disk_metrics
    from storage_budget import archive_status
    from storage_capacity import ALLOCATION_BYTES

    worker = archive_status(conn)
    proof = worker.get('latestVerifiedAttempt') or {}
    health = aiven_health.status().get('latest') or {}
    volume = render_disk_metrics.report()
    return dict(rotationState=worker.get('rotationState'), forecast=worker.get('driveForecast') or {},
                renderUsed=volume.get('diskUsage') if volume.get('status') == 'observed' else None,
                renderLimit=ALLOCATION_BYTES, aivenDatabase=health.get('databaseBytes'),
                verifiedAt=proof.get('updatedAt'),
                restoreAt=proof.get('updatedAt') if proof.get('restoreVerified') else None,
                driveRequests=proof.get('driveHttpRequests'),
                attempt=(worker.get('latestPersistedAttempt') or {}).get('status'))
