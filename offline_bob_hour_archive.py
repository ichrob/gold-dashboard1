"""Read-only bounded recovery from Bob's EXISTING candle evidence archive.

No schema changes, new retention, network, or live wiring. Archived candles use
Bob's original source identity; quote side is unspecified in the existing
schema and is never invented. Any conflicting historical revision is rejected.
"""
import candle_reliability as archive

HOUR = 3_600_000
MAX_MISSING = 12


def recover_original_hours(conn, source_key, missing_clocks, *, now_ms):
    """Return an isolated research candidate for exactly requested H1 clocks.

    The caller owns an existing read-only/statement-timeout-bounded connection.
    At most 12 primary-key-prefix probes and two revisions per clock. A missing
    or ambiguous clock never becomes a generated candle. No whole-table scan.
    """
    if (source_key not in ("biquote/1h", "xaus/1h")
            or type(now_ms) is not int
            or not isinstance(missing_clocks, (list, tuple))
            or not 0 < len(missing_clocks) <= MAX_MISSING
            or any(type(t) is not int or t <= 0 or t % HOUR
                   or t + HOUR > now_ms for t in missing_clocks)
            or len(set(missing_clocks)) != len(missing_clocks)):
        raise ValueError("invalid bounded archive request")
    recovered, missing, ambiguous, invalid = [], [], [], []
    for clock in sorted(missing_clocks):
        rows = conn.execute("""SELECT open_time,payload,fingerprint,
                   encode(sha256(convert_to(payload::text,'UTF8')),'hex')
            FROM bob_candle_evidence WHERE source_key=%s AND open_time=%s
            ORDER BY fingerprint LIMIT 2""", (source_key, clock)).fetchall()
        if not rows:
            missing.append(clock)
            continue
        if len(rows) != 1:
            ambiguous.append(clock)
            continue
        at, payload, fingerprint, calculated_fingerprint = rows[0]
        try:
            if (at != clock or not isinstance(payload, dict)
                    or payload.get("openTime") != clock
                    or not isinstance(fingerprint, str) or len(fingerprint) != 64
                    or any(c not in "0123456789abcdef" for c in fingerprint)
                    or fingerprint != calculated_fingerprint):
                raise ValueError("archive identity mismatch")
            bar = archive.validated(source_key, [payload], now=now_ms/1000)[0]
        except (ValueError, TypeError, KeyError):
            invalid.append(clock)
            continue
        recovered.append({"bar": bar, "fingerprint": fingerprint,
                          "originalOpenAt": clock,
                          "kind": "archive-original"})
    return {"version": "bounded-original-hour-lookup-v1",
            "researchOnly": True, "tradeApproved": False,
            "sourceKey": source_key, "calculatedAt": now_ms,
            "recovered": recovered, "missingClocks": missing,
            "ambiguousClocks": ambiguous, "invalidClocks": invalid,
            "complete": len(recovered) == len(missing_clocks)}
