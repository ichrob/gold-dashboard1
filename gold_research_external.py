"""One scheduled daily report on a private Linux/Termux executor."""
import base64
import json
import os
import subprocess
import time
from pathlib import Path
from datetime import datetime, timezone
from urllib import request
from urllib.parse import urlsplit

from closed_market_policy import closed_seconds

import psycopg

import gold_research_daily as daily
import gold_research_preflight as preflight
import memory_watch


def headroom():
    sample = memory_watch.snapshot()
    if sample.get("limitMiB") is not None:
        return preflight.headroom(sample)
    # Android may expose only the host's MemAvailable. Fail closed if hidden.
    with open("/proc/meminfo", encoding="ascii") as stream:
        sizes = {parts[0]: int(parts[1]) / 1024 for line in stream
                 if (parts := line.split()) and parts[0] in ("MemTotal:", "MemAvailable:")}
    total = sizes.get("MemTotal:")
    available = sizes.get("MemAvailable:")
    # This is handset-wide memory, including Android and other apps. Use
    # absolute available memory for this bounded worker on a shared device.
    allowed = total is not None and available is not None and 512 <= available <= total
    return dict(allowed=allowed, usedMiB=total-available if total and available else None,
                limitMiB=total, reason="handset_available_memory" if allowed else "low_handset_memory")


def main():
    if os.environ.get("RENDER") or os.environ.get("RENDER_SERVICE_ID"):
        raise SystemExit("External executor required")
    now = datetime.now(timezone.utc)
    local = now.astimezone(daily.ZONE)
    if local.weekday() >= 5 or local.hour != 20 or closed_seconds("gold", int(now.timestamp()*1000)):
        return 0
    endpoint = os.environ.get("BOB_RESEARCH_DISPATCH_URL", "https://bob-intraday-dispatch.robsimon.workers.dev").rstrip("/")
    if urlsplit(endpoint).scheme != "https":
        raise ValueError("HTTPS dispatch endpoint required")
    token = os.environ.get("BOB_RESEARCH_DEVICE_TOKEN")
    key = Path.home() / ".config/bob-research/dispatch-pairing.pem"

    class NoRedirect(request.HTTPRedirectHandler):
        def redirect_request(self, *args):
            return None

    opener = request.build_opener(NoRedirect())
    def dispatch(path, extra=None):
        headers = {"User-Agent": "Bob-Samsung-Research/1.0", **(extra or {})}
        if token:
            headers["Authorization"] = "Bearer " + token
        else:
            stamp = str(int(time.time()))
            message = "\n".join([stamp, "POST", path, headers.get("X-Report-Day", ""),
                                 headers.get("X-Report-Lease", "")])
            signature = subprocess.run(["openssl", "dgst", "-sha256", "-sign", str(key)],
                                       input=message.encode(), capture_output=True, check=True, timeout=5)
            headers.update({"X-Device-Time": stamp,
                            "X-Device-Signature": base64.b64encode(signature.stdout).decode()})
        req = request.Request(endpoint + path, method="POST", headers=headers)
        return opener.open(req, timeout=8)

    with dispatch("/claim") as response:
        if response.status == 204:
            return 0
        claim = json.loads(response.read(512))
    if claim["day"] != local.date().isoformat():
        raise ValueError("dispatch day mismatch")

    def db():
        return psycopg.connect(os.environ["BOB_RESEARCH_DATABASE_URL"],
                               sslmode="verify-full", connect_timeout=6,
                               application_name="bob_external_research")
    if os.environ.get("BOB_RESEARCH_DATABASE_URL"):
        result = daily.run_once(db, now=now, headroom=headroom)
    else:
        from gold_research_handset_data import run
        result = run(opener, key, now, headroom)
    if result["status"] in ("stored", "already_stored"):
        with dispatch("/complete", {"X-Report-Day": claim["day"], "X-Report-Lease": claim["lease"]}):
            pass
    print("BOB_EXTERNAL_RESEARCH", result["status"], flush=True)
    return 0 if result["status"] in ("stored", "already_stored", "outside_window",
                                     "market_closed") else 1


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except Exception as exc:
        raise SystemExit("BOB_EXTERNAL_RESEARCH error=" + type(exc).__name__) from None
