"""Run the published report algorithm on the handset using bounded archive pages."""
import base64
from collections import Counter
import json
import subprocess
import time
from urllib import request

import candle_reliability
import gold_research_daily as daily
from gold_research_handoff import PATH, PAGE, signed_message


def call(opener, key, payload):
    body = json.dumps(payload, separators=(",",":"), allow_nan=False).encode()
    stamp = str(int(time.time()))
    signature = subprocess.run(["openssl","dgst","-sha256","-sign",str(key)],
                               input=signed_message(stamp, body), capture_output=True, check=True, timeout=5)
    req = request.Request("https://bob-push-service.onrender.com"+PATH, data=body, headers={
        "Content-Type":"application/json", "X-Device-Time":stamp,
        "X-Device-Signature": base64.b64encode(signature.stdout).decode()})
    with opener.open(req, timeout=10) as response:
        data = response.read(512*1024+1)
    if len(data)>512*1024:
        raise ValueError("Research response too large")
    return json.loads(data)


def read_archive(send, now):
    records = []
    bound = daily.archive.MAX_RECORDS
    cursor = None
    while len(records) <= bound:
        page = send("page", before=cursor)["rows"]
        if len(page)>PAGE:
            raise ValueError("Archive page too large")
        for clock, fingerprint, bar in page:
            pair = [clock, fingerprint]
            if cursor is not None and pair >= cursor:
                raise ValueError("Unordered archive page")
            records.append((clock, bar))
            cursor = pair
            if len(records)>bound:
                break
        if len(page)<PAGE:
            break
    clipped = len(records)>bound
    if clipped:
        cutoff_clock = records[-1][0]
        records = [row for row in records[:bound] if row[0]!=cutoff_clock]
    counts = Counter(clock for clock,_ in records)
    rows = []
    for clock, bar in reversed(records):
        if counts[clock]==1:
            if type(clock) is not int or not isinstance(bar,dict) or bar.get("openTime")!=clock:
                raise ValueError("Archive clock mismatch")
            rows.append(dict(bar,openTime=clock))
    checked = []
    for i in range(0,len(rows),PAGE):
        checked.extend(candle_reliability.validated(daily.archive.SOURCE, rows[i:i+PAGE], now=now.timestamp()))
    daily.center.lab.normalize(checked)
    return checked, dict(sourceKey=daily.archive.SOURCE, archiveAsOf=now.isoformat(),
                         rowLimit=bound, clipped=clipped, ambiguousClocks=sum(n>1 for n in counts.values()),
                         historicalAvailabilityVerified=False, referenceKind="broker_XAU_USD_not_verified_spot")


def run(opener, key, now, headroom):
    now = now.replace(microsecond=0)
    def send(action, **kwargs):
        return call(opener, key, dict(action=action, cutoff=int(now.timestamp()), **kwargs))
    if not headroom()["allowed"]:
        return {"status":"deferred_memory"}
    start = send("start")
    if start["status"] != "ready":
        return start
    raw, evidence = read_archive(send, now)
    if not headroom()["allowed"]:
        return {"status":"deferred_memory"}
    t = time.monotonic()
    report = daily.center.run(raw)
    report["archiveEvidence"] = evidence
    report["forwardReview"] = daily.forward.advance(raw, report, start["previous"], now=now)
    elapsed = time.monotonic()-t
    after = headroom()
    if not after["allowed"] or elapsed > daily.preflight.MAX_CALC_SECONDS:
        return {"status":"deferred_resource_after_calculation"}
    report["operatingSample"] = dict(calculationSeconds=round(elapsed,3), afterCalculation=after,
                                     sustainedHeadroomVerified=False, executor="samsung")
    daily.validate_report(report)
    return send("store", report=report)
