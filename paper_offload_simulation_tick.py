"""Run one original paper transition in a separate Python process.

The caller supplies an atomic input snapshot and an existing checkpoint.
The returned digest is the expected predecessor for the next durable commit.
"""
import sys

import confirmed_scenario_shadow as shadow
import independent_intraday_paper as intraday
from paper_offload_entry_pilot import MAX_BYTES, canonical, decode, digest


def advance_checked(request, *, reuse_signal_context=False, owned_state=False):
    fields = {"protocol", "state", "expectedStateDigest", "now", "market", "bundle"}
    if not isinstance(request, dict) or request.get("protocol") != "bob-paper-tick-v1":
        raise ValueError("unknown protocol")
    state = request.get("state")
    if not isinstance(state, dict):
        raise ValueError("missing checkpoint")
    version = state.get("version")
    if version == shadow.VERSION:
        fields.add("profiles")
        if (not isinstance(request.get("profiles"), dict)
                or state.get("realOrders") is not False
                or not isinstance(state.get("lastBars"), dict)
                or not isinstance(state.get("active"), list)
                or not isinstance(state.get("recent"), list)
                or not isinstance(state.get("profiles"), dict)
                or type(state.get("scenarios")) is not int
                or type(state.get("capacityRejected")) is not int):
            raise ValueError("incomplete scenario checkpoint or profile snapshot")
    elif version == intraday.VERSION:
        if not isinstance(state.get("accounts"), dict) or not state["accounts"]:
            raise ValueError("incomplete intraday checkpoint")
    else:
        raise ValueError("unknown simulation")
    if set(request) != fields or any(not isinstance(request[k], dict) for k in ("bundle", "market")):
        raise ValueError("incomplete input snapshot")
    now, previous, started = request["now"], state.get("checkedAt"), state.get("startedAt")
    if (any(type(x) is not int for x in (started, previous, now))
            or not 0 < started <= previous < now <= 253402214400000):
        raise ValueError("expected an existing checkpoint and a newer observation")
    before = digest(state)
    if before != request["expectedStateDigest"]:
        raise ValueError("checkpoint digest mismatch")
    args = (state, request["bundle"], request["market"], now)
    if version == shadow.VERSION:
        transition = shadow.advance_owned if owned_state else shadow.advance
        result = transition(*args, request["profiles"])
    else:
        result = (intraday.advance(*args, reuse_signal_context=True)
                  if reuse_signal_context else intraday.advance(*args))
    if result.get("version") != version or result.get("checkedAt") != now:
        raise ValueError("simulation did not accept observation")
    return result


def evaluate(request):
    result = advance_checked(request)
    return dict(previousStateDigest=request["expectedStateDigest"], nextStateDigest=digest(result),
                inputDigest=digest(request), state=result, persisted=False, realOrders=False)


def main():
    try:
        request = decode(sys.stdin.buffer.read(MAX_BYTES + 1))
        sys.stdout.buffer.write(canonical(evaluate(request)) + b"\n")
    except (ValueError, TypeError, KeyError, OverflowError, RecursionError):
        print("simulation-tick-rejected", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
