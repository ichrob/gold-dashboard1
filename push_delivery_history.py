"""Private, bounded history of push-provider attempts (not device receipts).

Only diagnostic_history's fixed, redacted projection is returned. A TEST
message can never be counted as a verified live market signal, and accepting
a Web Push request never proves it appeared on an Android device.
"""
from datetime import datetime, timedelta, timezone
from bob_diagnostics import shape, project
import push_receipt

PAGE_SIZE = 100
MAX_OFFSET = 9900
FIELDS = shape("outcome", "httpStatus", "direction", "signalBarAt", "dataAt",
               "test", "synthetic", "generatedAt", "analysisRequestedAt",
               "analysisCompletedAt", "providerStartedAt", "providerDurationMs", eventKinds=[None])


def latency(record):
    """Non-negative clock differences only; no inference of Android display."""
    import math
    def diff(end,start):
        if any(type(v) not in (int,float) or not math.isfinite(v) or v<=0 for v in (end,start)):
            return None
        return round(end-start) if end>=start else None
    provider=record.get('providerStartedAt')
    receipt=record.get('browserShowAt')
    try:receipt=datetime.fromisoformat(receipt).timestamp()*1000 if isinstance(receipt,str) else None
    except (ValueError,OverflowError):receipt=None
    receipt_lag = diff(receipt,record.get('dataAt'))
    return dict(sourceToGeneratedMs=diff(record.get('generatedAt'),record.get('dataAt')),
        analysisPipelineMs=diff(record.get('analysisCompletedAt'),record.get('analysisRequestedAt')),
        generatedToProviderMs=diff(provider,record.get('generatedAt')),
        # Compatible old field; both values measure the server-side receipt
        # persistence time, NOT when the browser first showed a notification.
        sourceToBrowserReceiptMs=receipt_lag,
        sourceToReceiptStoredMs=receipt_lag,
        scope='server-clocks-and-receipt-storage-not-browser-or-Android-display')


def arguments(value=None, now=None):
    if value is None:
        value = {}
    if not isinstance(value, dict) or set(value) - {"start", "end", "offset"}:
        raise ValueError("Only start, end and offset are supported")
    now = now or datetime.now(timezone.utc)

    def timestamp(key, default):
        raw = value.get(key)
        if raw is None:
            if key in value:
                raise ValueError("A timestamp cannot be null")
            return default
        if not isinstance(raw, str) or len(raw) > 40:
            raise ValueError("Invalid timestamp")
        try:
            parsed = datetime.fromisoformat(raw.replace("Z", "+00:00"))
            if parsed.tzinfo is None:
                raise ValueError("Explicit timezone required")
            return parsed.astimezone(timezone.utc)
        except (ValueError, OverflowError):
            raise ValueError("Invalid timezone-aware timestamp") from None

    end = timestamp("end", now)
    start = timestamp("start", end - timedelta(hours=24))
    offset = value.get("offset", 0)
    if type(offset) is not int or not 0 <= offset <= MAX_OFFSET:
        raise ValueError("Invalid offset")
    if not timedelta(0) < end - start <= timedelta(hours=24):
        raise ValueError("Window must be greater than zero and at most 24 hours")
    return {"start": start.isoformat(), "end": end.isoformat(), "offset": offset}


def report(conn, value=None):
    args = arguments(value)
    if conn is None:
        from operations_ledger import delivery_page
        rows = delivery_page(args)
    else:
        rows = conn.execute(
            """SELECT id, recorded_at, payload
               FROM bob_diagnostic_history
               WHERE stage = 'push-delivery' AND payload->>'outcome' IS DISTINCT FROM 'browser-receipt'
                 AND recorded_at >= %s AND recorded_at < %s
               ORDER BY recorded_at, id LIMIT %s OFFSET %s""",
            (args["start"], args["end"], PAGE_SIZE + 1, args["offset"]),
        ).fetchall()
    has_more = len(rows) > PAGE_SIZE
    records = []
    delivery_ids = []
    for row_id, recorded_at, stored in rows[:PAGE_SIZE]:
        fields = project(stored, FIELDS)
        receipt_id = stored.get('receiptId') if isinstance(stored, dict) else None
        if not isinstance(receipt_id, str) or len(receipt_id) != 32 or any(c not in '0123456789abcdef' for c in receipt_id):
            receipt_id = None
        delivery_ids.append(receipt_id)
        test = (fields.get("test") is True or fields.get("synthetic") is True)
        records.append({
            "id": str(row_id),
            "attemptedAt": recorded_at.isoformat(),
            **fields,
            "classification": "synthetic-test" if test else "not-marked-test",
            "handsetReceipt": "not-verified",
            "browserShowReceipt": "not-verified",
            "marketEventVerified": False,
        })
    # This is a separate, restricted, signed browser-acknowledgement read.
    # A resolved showNotification() is NOT evidence of the Android tray.
    requested = list({rid for rid in delivery_ids if rid})
    acknowledgments = {}
    if requested:
        # Receipt rows have deterministic primary keys derived from the signed
        # delivery id and state.  Resolve at most two keys per page item rather
        # than grouping the complete seven-day JSON journal.
        receipt_keys = {
            push_receipt.event_id(rid, state): (rid, state)
            for rid in requested for state in push_receipt.STATES
        }
        if conn is None:
            from operations_ledger import receipts
            found = receipts(receipt_keys)
        else:
            found = conn.execute('''SELECT id,payload->>'receiptId',payload->>'receiptState',recorded_at
                 FROM bob_diagnostic_history
                 WHERE id=ANY(%s) AND stage='push-delivery'
                   AND payload->>'outcome'='browser-receipt'
                   AND recorded_at >= now()-interval '7 days'
                 ORDER BY id''', (list(receipt_keys),)).fetchall()
        for row_id, rid, state, at in found:
            if (receipt_keys.get(row_id)==(rid,state)
                    and isinstance(at,datetime)):
                acknowledgments.setdefault(rid, {})[state] = at.isoformat()
    for record, rid in zip(records, delivery_ids):
        proof = acknowledgments.get(rid, {})
        if proof.get('show-resolved') or proof.get('clicked'):
            record['browserShowReceipt'] = 'confirmed' if proof.get('show-resolved') else 'inferred-from-click'
            record['browserShowAt'] = proof.get('show-resolved')
        if proof.get('clicked'):
            record['handsetReceipt'] = 'notification-click-confirmed'
            record['notificationClickedAt'] = proof['clicked']
    for record in records:
        record["latency"]=latency(record)
    return {
        "status": "observed" if records else "empty",
        "readOnly": True,
        "realOrders": False,
        "timezone": "Europe/Zurich",
        "window": args,
        "retentionDays": 7,
        "records": records,
        "nextOffset": args["offset"] + PAGE_SIZE if has_more else None,
        "scope": "provider-attempts-plus-signed-browser-receipts",
        "limitations": [
            "Test messages are synthetic, never evidence of a live market event.",
            "Not marked TEST does not establish a real market trigger; correlate original decision times separately.",
            "Provider acceptance does not establish Android display or user acknowledgement.",
            "showNotification resolution proves only browser API acceptance, not visible Android tray display.",
            "A signed notification click is browser user interaction; it is not independent OS delivery telemetry.",
            "Earlier attempts before deployment are not backfilled.",
            "This is a seven-day best-effort asynchronous journal; missing rows are not proof no push was sent.",
        ],
    }
