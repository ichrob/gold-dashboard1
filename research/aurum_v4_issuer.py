"""Bounded SG issuer projection for the existing private observer, using its current membership."""
import argparse
import concurrent.futures
import datetime as dt
import hashlib
import json
import math
import re
import time
import urllib.request

BASE = "https://www.sg-zertifikate.de/EmcWebApi/api/Products/"


def project(isin, header, props, checked, digests):
    day = dt.datetime.fromtimestamp(checked / 1000, dt.timezone.utc).date().isoformat()
    if (header.get("Isin") != isin or header.get("ExchangeCode") != "CBDE"
            or header.get("AssetNMP") != "XAUUSD" or header.get("AssetCurrency") != "USD"
            or header.get("Currency") != "EUR" or type(header.get("Id")) is not int
            or header["Id"] < 1 or header.get("ProductClassificationId") not in (43, 45, 47)):
        return None
    base = dict(isin=isin, checked=checked, day=day, id=header["Id"], hashes=digests)
    if header.get("Status") not in (1, 65) or header.get("TodayBarrierHitDate"):
        return dict(base, state="issuer_inactive_or_barrier", rawStatus=header.get("Status"))
    if not isinstance(props, list) or len(props) > 512:
        return None
    fields = {v["Name"]: v for v in props}
    if len(fields) != len(props):
        return None
    def value(k):
        return fields.get(k, {}).get("Value")
    def suffix(k):
        return (fields.get(k, {}).get("Suffix") or "").strip()
    if value("Isin") != isin or value("PutOrCall") not in ("Call", "Put"):
        return None
    name = str(value("ClassificationName"))
    expiry = header.get("MaturityDate")
    if (expiry is None and not re.search("open-end|unlimited", name, re.I)
            or expiry is not None and expiry[:10] <= day):
        return None
    if str(value("IsQuanto")).lower() not in ("false", "nein", "0", "no"):
        return None
    clock = value("StrikeBarrierUpdateTime")
    if not isinstance(clock, str) or clock[:10] != day:
        return None
    barrier = "BarrierTurboCertificate" if "BarrierTurboCertificate" in fields else "Barrier"
    ko, strike, divisor = value(barrier), value("Strike"), value("Ratio")
    if (not all(type(v) in (int, float) and math.isfinite(v) and v > 0 for v in (ko, strike, divisor))
            or suffix(barrier) != "USD" or suffix("Strike") != "USD" or suffix("Ratio") != ":1"):
        return None
    side = "LONG" if value("PutOrCall") == "Call" else "SHORT"
    if (ko-strike)*(1 if side == "LONG" else -1) < 0:
        return None
    return dict(base, state="dated_issuer", sourceTimeRaw=clock, direction=side, ratio=1/divisor, ko=ko, strike=strike)


def read(path):
    req = urllib.request.Request(BASE+path, headers={"User-Agent": "Aurum private research/4", "Accept": "application/json"})
    with urllib.request.urlopen(req, timeout=8) as response:
        if response.geturl() != BASE+path:
            raise ValueError("unexpected origin")
        raw = response.read(600001)
    if len(raw) > 600000:
        raise ValueError("size")
    return json.loads(raw), hashlib.sha256(raw).hexdigest()


def fetch(isin):
    try:
        h, hd = read(isin)
        if h.get("Isin") != isin or type(h.get("Id")) is not int or h["Id"] <= 0:
            return None
        p, pd = read("AllProperties/"+str(h["Id"]))
        return project(isin, h, p, time.time_ns()//1000000, [hd, pd])
    except (ValueError, TypeError, KeyError, OSError):
        return None


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("membership", help="private JSON returned by product_request")
    request = json.loads(parser.parse_args().membership)
    ids = request["ids"]
    if (not re.fullmatch("[a-f0-9]{64}", request["snapshot"]) or not isinstance(ids, list) or len(ids)>12
            or len(set(ids))!=len(ids) or any(not re.fullmatch("DE000[A-Z0-9]{6}[0-9]", i) for i in ids)):
        raise ValueError("invalid membership")
    with concurrent.futures.ThreadPoolExecutor(max_workers=3) as pool:
        print(json.dumps(dict(snapshot=request["snapshot"], rows=[v for v in pool.map(fetch, ids) if v]),allow_nan=False))
