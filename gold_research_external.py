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


_EXECUTOR_RECEIPT_FIELDS = {
    "schemaVersion", "executor", "stage", "updatedAt", "lastInvokedAt",
    "lastLocalDay", "lastLocalHour", "lastInvocationSource", "lastInvocationStatus", "lastWindowAt",
    "lastWindowDay", "lastClaimAttemptAt", "lastClaimDay", "lastClaimStatus",
    "lastClaimLeaseObserved", "lastResultAt", "lastResultDay", "lastResultStatus",
    "lastCompleteAt", "lastCompleteDay", "lastCompleteStatus", "lastErrorAt",
    "lastErrorType",
}


def _write_executor_receipt(stage, now, **updates):
    """Keep a bounded, non-secret handset receipt without blocking research."""
    configured = os.environ.get("BOB_RESEARCH_EXECUTOR_RECEIPT_PATH")
    path = (Path(configured).expanduser() if configured else
            Path.home() / ".local/state/bob-research/executor-receipt.json")
    state = {}
    try:
        if path.exists():
            loaded = json.loads(path.read_text(encoding="utf-8"))
            if isinstance(loaded, dict):
                state = {key: value for key, value in loaded.items()
                         if key in _EXECUTOR_RECEIPT_FIELDS}
    except (OSError, TypeError, ValueError):
        state = {}
    try:
        observed_at = now.astimezone(timezone.utc).isoformat()
        state.update({"schemaVersion": 1, "executor": "samsung", "stage": stage,
                      "updatedAt": observed_at})
        state.update({key: value for key, value in updates.items()
                      if key in _EXECUTOR_RECEIPT_FIELDS})
        path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        temporary = path.with_name(path.name + ".tmp")
        temporary.write_text(json.dumps(state, sort_keys=True, separators=(",", ":")) + "\n",
                             encoding="utf-8")
        temporary.chmod(0o600)
        os.replace(temporary, path)
    except (OSError, TypeError, ValueError):
        # Diagnostics must never suppress or replace the signed report path.
        return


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
    observed_at = now.isoformat()
    invocation_source = os.environ.get("BOB_RESEARCH_INVOCATION_SOURCE")
    if invocation_source != "registered-entry-2251":
        invocation_source = "unknown"
    _write_executor_receipt("invoked", now, lastInvokedAt=observed_at,
                            lastLocalDay=local.date().isoformat(),
                            lastLocalHour=local.hour,
                            lastInvocationSource=invocation_source)
    if local.weekday() >= 5 or local.hour != 20 or closed_seconds("gold", int(now.timestamp()*1000)):
        _write_executor_receipt("outside-window", now,
                                lastInvocationStatus="outside-window")
        return 0
    _write_executor_receipt("window-ready", now, lastWindowAt=observed_at,
                            lastWindowDay=local.date().isoformat())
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
            claim_at = datetime.now(timezone.utc)
            _write_executor_receipt("claim-empty", claim_at,
                                    lastClaimAttemptAt=claim_at.isoformat(),
                                    lastClaimDay=local.date().isoformat(),
                                    lastClaimStatus="empty",
                                    lastClaimLeaseObserved=False)
            return 0
        claim = json.loads(response.read(512))
    if claim["day"] != local.date().isoformat():
        raise ValueError("dispatch day mismatch")
    claim_at = datetime.now(timezone.utc)
    _write_executor_receipt("claim-acquired", claim_at,
                            lastClaimAttemptAt=claim_at.isoformat(),
                            lastClaimDay=claim["day"], lastClaimStatus="acquired",
                            lastClaimLeaseObserved=bool(claim.get("lease")))

    def db():
        return psycopg.connect(os.environ["BOB_RESEARCH_DATABASE_URL"],
                               sslmode="verify-full", connect_timeout=6,
                               application_name="bob_external_research")
    if os.environ.get("BOB_RESEARCH_DATABASE_URL"):
        result = daily.run_once(db, now=now, headroom=headroom)
    else:
        from gold_research_handset_data import run
        result = run(opener, key, now, headroom)
    result_at = datetime.now(timezone.utc)
    _write_executor_receipt("result", result_at, lastResultAt=result_at.isoformat(),
                            lastResultDay=claim["day"],
                            lastResultStatus=result.get("status"))
    if result["status"] in ("stored", "already_stored"):
        with dispatch("/complete", {"X-Report-Day": claim["day"], "X-Report-Lease": claim["lease"]}):
            pass
        complete_at = datetime.now(timezone.utc)
        _write_executor_receipt("complete", complete_at,
                                lastCompleteAt=complete_at.isoformat(),
                                lastCompleteDay=claim["day"],
                                lastCompleteStatus="signed")
    print("BOB_EXTERNAL_RESEARCH", result["status"], flush=True)
    return 0 if result["status"] in ("stored", "already_stored", "outside_window",
                                     "market_closed") else 1


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except Exception as exc:
        failed_at = datetime.now(timezone.utc)
        _write_executor_receipt("error", failed_at, lastErrorAt=failed_at.isoformat(),
                                lastErrorType=type(exc).__name__)
        raise SystemExit("BOB_EXTERNAL_RESEARCH error=" + type(exc).__name__) from None
