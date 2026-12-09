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


def recover_external_original_hours(opener, token, source_key, missing_clocks, *,
                                    now_ms, coverage):
    """Bounded external research reader, using independently supplied receipts.

    The operator must provide a verified original-source coverage receipt for
    the exact requested clocks, including empty clocks and fingerprint checks.
    A manifest's presence or D1-native OHLC equality does not establish this.
    This reader makes one bounded HTTPS request and never accesses PostgreSQL.
    It is deliberately not a live cutover authorization.
    """
    from cloudflare_candle_history_receipt import HEX64, normalized_page, receipt
    if (source_key not in ("biquote/1h", "xaus/1h")
            or type(now_ms) is not int or not isinstance(missing_clocks, (list, tuple))
            or not 0 < len(missing_clocks) <= MAX_MISSING
            or any(type(t) is not int or t <= 0 or t % HOUR
                   or t + HOUR > now_ms for t in missing_clocks)
            or len(set(missing_clocks)) != len(missing_clocks)):
        raise ValueError("invalid bounded archive request")
    if (not token or not isinstance(coverage, dict)
            or coverage.get("sourceKey") != source_key
            or coverage.get("version") != "original-hour-coverage-v1"
            or not isinstance(coverage.get("manifest"), str)
            or not HEX64.fullmatch(coverage["manifest"])
            or not isinstance(coverage.get("sourceReceiptSha256"), str)
            or not HEX64.fullmatch(coverage["sourceReceiptSha256"])
            or type(coverage.get("asOfMs")) is not int
            or not max(missing_clocks)+HOUR <= coverage["asOfMs"] <= now_ms):
        raise ValueError("independent archive coverage unavailable")
    deltas = coverage.get("deltas")
    expected = coverage.get("clocks")
    if (not isinstance(deltas,list) or len(deltas)>8 or len(set(deltas))!=len(deltas)
            or any(not isinstance(d,str) or not HEX64.fullmatch(d) for d in deltas)
            or not isinstance(expected,dict)
            or set(expected) != {str(t) for t in missing_clocks}):
        raise ValueError("incomplete archive coverage")
    # Clock receipts are from the independently verified original snapshot,
    # not from the destination response. For unique rows, the original
    # PostgreSQL fingerprint must have been independently checked at source.
    for proof in expected.values():
        if (not isinstance(proof,dict) or type(proof.get("count")) is not int
                or not 0 <= proof["count"] <= 500
                or not isinstance(proof.get("sha256"),str)
                or not HEX64.fullmatch(proof["sha256"])
                or (proof["count"] == 1 and type(proof.get("fingerprintValid")) is not bool)):
            raise ValueError("invalid original clock receipt")
    page, at, stamp, first, before = _hour_page(opener, token, source_key, missing_clocks,
        coverage["manifest"], coverage["asOfMs"], deltas)
    rows=normalized_page(page.get("archiveRevisions"),now=at.timestamp())
    grouped={clock:[] for clock in missing_clocks}
    for row in rows:
        clock=row["open_time"]
        if row["source_key"]!=source_key or not first<=clock<before or row["recorded_at"]>stamp:
            raise ValueError("out-of-scope original revision")
        if clock in grouped:
            grouped[clock].append(row)
    recovered, missing, ambiguous, invalid = [], [], [], []
    for clock in sorted(missing_clocks):
        originals=grouped[clock]
        actual=receipt(originals,now=at.timestamp())
        proof=expected[str(clock)]
        if actual["count"]!=proof["count"] or actual["sha256"]!=proof["sha256"]:
            raise ValueError("original clock coverage mismatch")
        if not originals:
            missing.append(clock)
        elif len(originals)>1:
            ambiguous.append(clock)
        elif not proof["fingerprintValid"]:
            invalid.append(clock)
        else:
            row=originals[0]
            recovered.append({"bar":row["payload"],"fingerprint":row["fingerprint"],
                              "originalOpenAt":clock,"kind":"archive-original"})
    return {"version":"bounded-original-hour-lookup-v1","researchOnly":True,
            "tradeApproved":False,"sourceKey":source_key,
            "calculatedAt":now_ms,"archiveAsOfMs":coverage["asOfMs"],
            "storage":"cloudflare-r2","recovered":recovered,"missingClocks":missing,
            "ambiguousClocks":ambiguous,"invalidClocks":invalid,
            "complete":len(recovered)==len(missing_clocks)}


def _hour_page(opener, token, source_key, missing_clocks, manifest, as_of_ms, deltas):
    import json
    from datetime import datetime, timezone
    from urllib.parse import urlencode
    from urllib.request import Request
    # Only these two original H1 series can select an archive endpoint.
    paths = {'biquote/1h': '/v1/candle-history/biquote/1h/page',
             'xaus/1h': '/v1/candle-history/xaus/1h/page'}
    if not isinstance(source_key, str) or source_key not in paths:
        raise ValueError('unsupported hour archive endpoint')
    before=max(missing_clocks)+HOUR
    first=min(missing_clocks)
    if before-first>128*HOUR:
        raise ValueError("hour request exceeds one archive page")
    at=datetime.fromtimestamp(as_of_ms/1000,timezone.utc)
    stamp=at.strftime("%Y-%m-%dT%H:%M:%S.%fZ")
    query=urlencode({"manifest":manifest,"asOf":stamp,
                     "beforeOpenTime":before,"firstOpenTime":first,"delta":deltas},doseq=True)
    url="https://bob-source-state.robsimon.workers.dev"+paths[source_key]+"?"+query
    with opener.open(Request(url,headers={"Authorization":"Bearer "+token,
                    "User-Agent":"Bob-External-Hour-Archive/1"}),timeout=3) as response:
        raw=response.read(1500001)
    if len(raw)>1500000:
        raise ValueError("external hour page exceeds budget")
    page=json.loads(raw)
    if (page.get("key")!=source_key or page.get("manifest")!=manifest
            or page.get("asOf")!=stamp or page.get("firstOpenTime")!=first
            or page.get("lastOpenTime")!=before-HOUR
            or page.get("nextBeforeOpenTime")!=(first if first>HOUR else None)):
        raise ValueError("external hour page boundary mismatch")
    return page, at, stamp, first, before


def _native_hours(opener, token, key, clocks, now_ms, manifest):
    """Read only original hours that closed after the confirmed writer drain."""
    import hashlib
    import json
    from cloudflare_candle_history_receipt import HEX64
    if not token or not isinstance(manifest, str) or not HEX64.fullmatch(manifest):
        raise ValueError("missing native hour reader configuration")
    page, _, _, first, before = _hour_page(opener, token, key, clocks, manifest, now_ms, [])
    if not isinstance(page.get("archiveRevisions"), list) or page["archiveRevisions"]:
        raise ValueError("unexpected legacy original in native hour window")
    revisions = page.get("d1Revisions")
    if not isinstance(revisions, list) or len(revisions) > 512:
        raise ValueError("incomplete native hour response")
    grouped = {clock: [] for clock in clocks}
    for row in revisions:
        clock, seen, raw = row["open_time"], row["d1_first_seen_ms"], row["payload"]
        if (type(clock) is not int or clock % HOUR or not first <= clock < before
                or type(seen) is not int or not clock + HOUR <= seen <= now_ms
                or not isinstance(raw, str)
                or hashlib.sha256(raw.encode()).hexdigest() != row["digest"]):
            raise ValueError("invalid native hour receipt")
        if clock in grouped:
            grouped[clock].append((raw, row["digest"]))
    recovered, missing, ambiguous, invalid = [], [], [], []
    for clock in sorted(clocks):
        values = grouped[clock]
        if not values:
            missing.append(clock)
        elif len(values) > 1:
            ambiguous.append(clock)
        else:
            raw, digest = values[0]
            try:
                payload = json.loads(raw)
                bar = archive.validated(key, [payload], now=now_ms/1000)[0]
                if bar["openTime"] != clock or bar != payload:
                    raise ValueError("native hour identity mismatch")
            except (ValueError, TypeError, KeyError, IndexError):
                invalid.append(clock)
                continue
            recovered.append(dict(bar=bar, fingerprint=digest, originalOpenAt=clock,
                                  kind="d1-native-original"))
    return dict(version="bounded-original-hour-lookup-v1", sourceKey=key,
                calculatedAt=now_ms, archiveAsOfMs=now_ms, storage="cloudflare-d1",
                researchOnly=True, tradeApproved=False, recovered=recovered,
                missingClocks=missing, ambiguousClocks=ambiguous, invalidClocks=invalid,
                complete=len(recovered)==len(clocks))


def pinned_hour_config():
    import hashlib
    import json
    import os
    raw=os.environ.get("BOB_EXTERNAL_HOUR_ARCHIVE_COVERAGE","")
    pin=os.environ.get("BOB_EXTERNAL_HOUR_ARCHIVE_COVERAGE_SHA256","")
    if not raw or len(raw.encode())>65536 or hashlib.sha256(raw.encode()).hexdigest()!=pin:
        raise ValueError("pinned original hour coverage unavailable")
    config=json.loads(raw)
    if not isinstance(config,dict) or config.get("legacyWriterDrainVerified") is not True:
        raise ValueError("original writer drain not verified")
    return config


def configured_external_hours(source_key, missing_clocks, *, now_ms):
    """Operator-configured, research-only routing. Never falls back to SQL.

    The coverage JSON must come from the independently verified original
    source, with a pinned checksum and evidence of the legacy writer drain.
    Its cutoff must be recent; stale or incomplete evidence is unavailable.
    Configuration alone is not a substitute for the external cutover audit.
    """
    import os
    from urllib.request import build_opener
    from bob_auth import NoRedirect
    config = pinned_hour_config()
    coverage=config.get("series",{}).get(source_key)
    native_clocks = []
    drain = config.get("nativeHoursAfterDrainMs")
    if drain is not None:
        if (type(drain) is not int or type(now_ms) is not int or not 0 < drain <= now_ms
                or source_key not in ("biquote/1h", "xaus/1h") or not isinstance(coverage, dict)
                or not isinstance(missing_clocks, (list, tuple))
                or not 0 < len(missing_clocks) <= MAX_MISSING
                or any(type(t) is not int or t <= 0 or t % HOUR or t + HOUR > now_ms
                       for t in missing_clocks) or len(set(missing_clocks)) != len(missing_clocks)):
            raise ValueError("invalid native hour boundary or request")
        # The stored clock is the hour's OPEN. A writer turned off mid-hour
        # cannot have stored that hour as a closed original; it belongs to
        # the native external side iff its CLOSE is after the proved drain.
        if min(missing_clocks) + HOUR > drain:
            return _native_hours(build_opener(NoRedirect()), os.environ.get("BOB_SOURCE_D1_TOKEN"),
                                 source_key, missing_clocks, now_ms, coverage.get("manifest"))
        native_clocks = [t for t in missing_clocks if t + HOUR > drain]
        missing_clocks = [t for t in missing_clocks if t + HOUR <= drain]
    final_pin = config.get("finalHourCatalogSha256")
    if final_pin is not None:
        from final_hour_inventory import final_coverage
        if drain is None or not isinstance(final_pin, str) or not isinstance(coverage, dict):
            raise ValueError("final inventory requires the original writer boundary")
        coverage = final_coverage(final_pin, source_key, missing_clocks, drain, now_ms,
                                  coverage.get("manifest"))
    elif (not isinstance(coverage,dict) or type(coverage.get("asOfMs")) is not int
            or not 0<=now_ms-coverage["asOfMs"]<=30000):
        raise ValueError("original hour coverage expired")
    # Bind the exact requested clocks to the independently verified receipt.
    entries=coverage.get("clocks")
    if not isinstance(entries,dict) or not isinstance(missing_clocks,(list,tuple)):
        raise ValueError("original hour coverage unavailable")
    requested={str(t) for t in missing_clocks}
    if not requested.issubset(entries):
        raise ValueError("original hour coverage incomplete")
    selected=dict(coverage,clocks={k:entries[k] for k in requested})
    opener = build_opener(NoRedirect())
    token = os.environ.get("BOB_SOURCE_D1_TOKEN")
    result = recover_external_original_hours(opener, token, source_key, missing_clocks,
                                             now_ms=now_ms, coverage=selected)
    if native_clocks:
        native = _native_hours(opener, token, source_key, native_clocks, now_ms, coverage["manifest"])
        for field in ("recovered", "missingClocks", "ambiguousClocks", "invalidClocks"):
            result[field].extend(native[field])
        result.update(storage="cloudflare-r2-and-d1", nativeHoursAfterDrainMs=drain,
                      nativeAsOfMs=now_ms, complete=result["complete"] and native["complete"])
    return result


def gap_plan(native, *, now_ms):
    """Find only bounded interior gaps of the newest 31 closed source bars.

    Known weekday maintenance adjacency is left intact. Large/unknown session
    boundaries are not expanded into a mass lookup. No future or stale source.
    """
    from datetime import datetime
    from zoneinfo import ZoneInfo
    if not isinstance(native, (list, tuple)):
        return None
    rows = [b for b in native[-64:] if isinstance(b, dict)
            and b.get("isOpen") is False and not b.get("providerIsOpen")]
    rows = rows[-31:]
    if len(rows) != 31:
        return None
    key = next((k+"/1h" for k,v in archive.SOURCES.items()
                if v == rows[-1].get("source")), None)
    if key is None:
        return None
    try:
        rows = archive.validated(key, rows, now=now_ms/1000)
    except (ValueError, TypeError, KeyError):
        return None
    if now_ms - rows[-1]["openTime"] > 2*HOUR:
        return None
    missing = []
    ny = ZoneInfo("America/New_York")
    for a,b in zip(rows, rows[1:]):
        gap = int((b["openTime"]-a["openTime"])//HOUR)
        if gap > MAX_MISSING+1:
            return None
        if gap == 2:
            clock = int(a["openTime"])+HOUR
            local = datetime.fromtimestamp(clock/1000, ny)
            if local.hour == 17 and local.weekday() < 4:
                continue
        missing.extend(range(int(a["openTime"])+HOUR, int(b["openTime"]), HOUR))
        if len(missing)>MAX_MISSING:
            return None
    return (key, missing, rows) if missing else None


def candidate_from_readback(native, response, *, now_ms):
    """Detached same-source candidate; final shadow DMI still validates it."""
    plan = gap_plan(native, now_ms=now_ms)
    if plan is None or not isinstance(response, dict):
        return []
    key, missing, rows = plan
    if (response.get("version") != "bounded-original-hour-lookup-v1"
            or response.get("sourceKey") != key
            or response.get("researchOnly") is not True
            or response.get("tradeApproved") is not False
            or response.get("complete") is not True
            or any(response.get(k) != [] for k in
                   ("missingClocks","ambiguousClocks","invalidClocks"))):
        return []
    recovered = response.get("recovered")
    if not isinstance(recovered,list) or len(recovered)!=len(missing):
        return []
    extra = []
    for entry in recovered:
        if not isinstance(entry, dict):
            return []
        storage = response.get("storage")
        native = storage == "cloudflare-d1"
        if storage == "cloudflare-r2-and-d1":
            boundary = response.get("nativeHoursAfterDrainMs")
            clock = entry.get("originalOpenAt")
            if type(boundary) is not int or type(clock) is not int:
                return []
            native = clock >= boundary
        if entry.get("kind") != ("d1-native-original" if native else "archive-original"):
            return []
        b = entry.get("bar")
        if not isinstance(b,dict) or entry.get("originalOpenAt")!=b.get("openTime"):
            return []
        fp = entry.get("fingerprint")
        if not isinstance(fp,str) or len(fp)!=64 or any(c not in "0123456789abcdef" for c in fp):
            return []
        extra.append(b)
    if sorted(b["openTime"] for b in extra)!=missing:
        return []
    try:
        combined = archive.validated(key, sorted(rows+extra,key=lambda b:b["openTime"]),
                                     now=now_ms/1000)
    except (ValueError,TypeError,KeyError):
        return []
    return combined
