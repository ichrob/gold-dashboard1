"""Read public official XML for the hourly Aurum observer. Output bounded JSON to stdout."""
import concurrent.futures
import datetime as dt
import email.utils
import hashlib
import json
import re
import time
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET

ECB = "https://www.ecb.europa.eu/stats/eurofxref/eurofxref-daily.xml"
FED = "https://www.federalreserve.gov/feeds/press_monetary.xml"
TREASURY = "https://home.treasury.gov/resource-center/data-chart-center/interest-rates/pages/xml"
LIMIT = 1_500_000


def parse(url, raw, seen):
    if len(raw) > LIMIT or b"<!DOCTYPE" in raw.upper() or b"<!ENTITY" in raw.upper():
        raise ValueError("unsupported XML")
    root = ET.fromstring(raw)
    digest = hashlib.sha256(raw).hexdigest()

    def observation(date, unit, value):
        return dict(url=url, seen=seen, digest=digest, date=date, unit=unit, value=value)

    if url == ECB:
        cubes = [e for e in root.iter() if "time" in e.attrib]
        if len(cubes) != 1:
            raise ValueError("expected one daily fixing")
        fx = {e.get("currency"): e.get("rate") for e in cubes[0]}
        return {k: observation(cubes[0].get("time"), "EUR" + c, float(fx[c]))
                for k, c in (("usd", "USD"), ("chf", "CHF"))}
    if url == FED:
        found = []
        for item in root.findall(".//item"):
            link = (item.findtext("link") or "").strip()
            if re.fullmatch(r"https://www\.federalreserve\.gov/newsevents/pressreleases/monetary\d{8}[a-z]\d*\.htm", link):
                when = email.utils.parsedate_to_datetime(item.findtext("pubDate")).astimezone(dt.timezone.utc)
                if when.timestamp() * 1000 <= seen:
                    found.append(when)
        when = max(found)
        return {"fed": observation(when.date().isoformat(), "FOMC", int(when.timestamp()*1000))}
    if not url.startswith(TREASURY + "?"):
        raise ValueError("unexpected source")
    rows = []
    for entry in root.findall("{*}entry"):
        date = entry.findtext(".//{*}NEW_DATE")
        val = entry.findtext(".//{*}BC_10YEAR")
        if date and val:
            rows.append((dt.date.fromisoformat(date[:10]).isoformat(), float(val)))
    date, val = max(rows)
    return {"yield10": observation(date, "US10Y", val)}


def fetch(url):
    try:
        request = urllib.request.Request(url, headers={"User-Agent": "Aurum private research observer/4"})
        with urllib.request.urlopen(request, timeout=6) as response:
            if urllib.parse.urlsplit(response.geturl()).netloc != urllib.parse.urlsplit(url).netloc:
                raise ValueError("unexpected origin")
            raw = response.read(LIMIT + 1)
        return parse(url, raw, time.time_ns() // 1_000_000)
    except (ValueError, OSError, TypeError, ET.ParseError):
        return {}


if __name__ == "__main__":
    month = dt.datetime.now(dt.timezone.utc).strftime("%Y%m")
    urls = [ECB, FED, TREASURY + "?data=daily_treasury_yield_curve&field_tdr_date_value_month=" + month]
    with concurrent.futures.ThreadPoolExecutor(max_workers=3) as pool:
        result = {k: v for packet in pool.map(fetch, urls) for k, v in packet.items()}
    print(json.dumps(result, allow_nan=False, separators=(",", ":")))
