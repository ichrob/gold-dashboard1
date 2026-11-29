"""One scheduled daily report on a private Linux/Termux executor."""
import os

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
    return preflight.headroom(dict(containerMiB=total-available if total and available else None,
                                   limitMiB=total))


def main():
    if os.environ.get("RENDER") or os.environ.get("RENDER_SERVICE_ID"):
        raise SystemExit("External executor required")
    def db():
        return psycopg.connect(os.environ["BOB_RESEARCH_DATABASE_URL"],
                               sslmode="verify-full", connect_timeout=6,
                               application_name="bob_external_research")
    result = daily.run_once(db, headroom=headroom)
    print("BOB_EXTERNAL_RESEARCH", result["status"], flush=True)
    return 0 if result["status"] in ("stored", "already_stored", "outside_window",
                                     "market_closed") else 1


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except Exception as exc:
        raise SystemExit("BOB_EXTERNAL_RESEARCH error=" + type(exc).__name__) from None
