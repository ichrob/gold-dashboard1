"""Isolated transport/parity pilot for the existing entry opportunity study.

Not wired into the production worker. No database, network, credentials,
scheduling, orders or state writes. The caller must eventually provide
durable single-writer fencing and compare-and-swap before any cutover.
"""
import hashlib
import json
import sys

import entry_opportunity_study as study

PROTOCOL = "bob-entry-opportunity-offload-v1"
MAX_BYTES = 512 * 1024
FIELDS = {"protocol", "expectedStateDigest", "state", "bundle", "market", "now"}


def canonical(value):
    raw = json.dumps(value, sort_keys=True, separators=(",", ":"),
                     ensure_ascii=True, allow_nan=False).encode("ascii")
    if len(raw) > MAX_BYTES:
        raise ValueError("payload-too-large")
    return raw


def digest(value):
    return hashlib.sha256(canonical(value)).hexdigest()


# Only fields read by entry_opportunity_study.advance. The study's nested
# plan/gate/zone values also become durable research evidence: do not truncate
# or silently rewrite them. Unknown nested schemas require a local fallback.
SPOT_FIELDS = {"xaus", "is_genuine_xauusd_spot", "spot_price_as_of", "spot_error"}
MARKET_FIELDS = {"ready", "priceFresh", "direction", "price", "dataAt"}
TRIAL_FIELDS = {"version", "comparisonOnly", "status", "direction",
                "checkedAt", "sourceAt", "barAt"}
ARM_FIELDS = {"allowed", "reason", "plan", "gate", "zone"}
PLAN_FIELDS = {"direction", "entry", "stop", "target"}
GATE_FIELDS = {"deviationAtr", "atr5m", "signalAgeMinutes", "barAt", "setup"}
ZONE_FIELDS = {"entrySuitable", "obstacle", "weakZones", "strongZones"}


def subset(obj, keys):
    return {key: obj[key] for key in keys if key in obj}


def scalar_subset(obj, keys):
    values = subset(obj, keys)
    if any(type(v) not in (str, int, float, bool, type(None)) for v in values.values()):
        raise ValueError("unsupported-study-scalar")
    return values


def checked_nested(obj, keys):
    if obj is None:
        return None
    if not isinstance(obj, dict) or not obj.keys() <= keys:
        raise ValueError("unsupported-study-evidence-schema")
    return scalar_subset(obj, keys)


def compact_request(state, bundle, market, now):
    """Prepare a minimal snapshot; no products, raw candles or other accounts.

    Not an external sender. A schema rejection must leave the original local
    path available; it must not become a fabricated neutral decision.
    """
    if not isinstance(bundle, dict) or not isinstance(market, dict):
        raise ValueError("input-shape")
    small_bundle = {}
    if "spots" in bundle:
        spots = bundle["spots"]
        if not isinstance(spots, dict):
            raise ValueError("unsupported-spot-shape")
        small_bundle["spots"] = scalar_subset(spots, SPOT_FIELDS)
    small_market = scalar_subset(market, MARKET_FIELDS)
    if "session" in market:
        session = market["session"]
        if not isinstance(session, dict):
            raise ValueError("unsupported-session-shape")
        small_market["session"] = scalar_subset(session, {"entryAllowed"})
    if "entryOpportunityStudy" in market:
        trial = market["entryOpportunityStudy"]
        if isinstance(trial, dict):
            small_trial = scalar_subset(trial, TRIAL_FIELDS)
            if "arms" in trial:
                arms = trial["arms"]
                if isinstance(arms, dict):
                    if not arms.keys() <= set(study.ARMS):
                        raise ValueError("unsupported-study-arm")
                    projected = {}
                    for name, arm in arms.items():
                        if not isinstance(arm, dict):
                            raise ValueError("unsupported-study-arm-shape")
                        chosen = scalar_subset(arm, {"allowed", "reason"})
                        if not arm.keys() <= ARM_FIELDS:
                            raise ValueError("unsupported-study-arm-evidence")
                        for key, fields in (("plan", PLAN_FIELDS), ("gate", GATE_FIELDS),
                                            ("zone", ZONE_FIELDS)):
                            if key in arm:
                                chosen[key] = checked_nested(arm[key], fields)
                        projected[name] = chosen
                    small_trial["arms"] = projected
                else:
                    raise ValueError("unsupported-study-arms-shape")
            small_market["entryOpportunityStudy"] = small_trial
        else:
            if trial is not None:
                raise ValueError("unsupported-study-shape")
            small_market["entryOpportunityStudy"] = None
    # The expected digest binds the complete existing checkpoint. No seeding,
    # resetting, price interpolation or source-clock changes.
    return {"protocol": PROTOCOL, "expectedStateDigest": digest(state),
            "state": state, "bundle": small_bundle, "market": small_market, "now": now}


def unique_object(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("duplicate-json-key")
        result[key] = value
    return result


def reject_constant(_value):
    raise ValueError("nonfinite-json-number")


def decode(raw):
    if len(raw) > MAX_BYTES:
        raise ValueError("request-too-large")
    return json.loads(raw, object_pairs_hook=unique_object,
                      parse_constant=reject_constant)


def evaluate(request):
    if not isinstance(request, dict) or set(request) != FIELDS:
        raise ValueError("request-shape")
    if request["protocol"] != PROTOCOL:
        raise ValueError("protocol-version")
    # A transport may send only an explicitly supplied existing state.
    # Never seed an account on a missing checkpoint.
    state = request["state"]
    if not isinstance(state, dict) or state.get("version") != study.VERSION:
        raise ValueError("missing-or-incompatible-state")
    if (not isinstance(state.get("arms"), dict)
            or set(state["arms"]) != set(study.ARMS)
            or not {"checkedAt", "startedAt", "active", "recent", "cycles",
                    "episodes", "completedPairs", "inconclusivePairs", "lastKey"} <= state.keys()):
        raise ValueError("incomplete-state")
    if not isinstance(request["bundle"], dict) or not isinstance(request["market"], dict):
        raise ValueError("input-shape")
    now = request["now"]
    if type(now) is not int or not 0 < now <= 253402214400000:
        raise ValueError("invalid-clock")
    previous = state["checkedAt"]
    if previous is not None and (not study.number(previous) or previous <= 0):
        raise ValueError("invalid-state-clock")
    if not study.number(state["startedAt"]) or not 0 < state["startedAt"] <= now:
        raise ValueError("invalid-start-clock")
    input_digest = digest(request)
    before = digest(state)
    if request["expectedStateDigest"] != before:
        raise ValueError("state-digest-mismatch")
    if previous is not None and now < previous:
        raise ValueError("out-of-order-clock")
    # Reuse the actual study unchanged: same source, stop, cost and session rules.
    output = study.advance(state, request["bundle"], request["market"], now)
    after = digest(output)
    return {
        "protocol": PROTOCOL, "strategyVersion": study.VERSION,
        "inputDigest": input_digest, "previousStateDigest": before,
        "nextStateDigest": after, "observationAt": now,
        "state": output, "report": study.brief(output),
        "changed": before != after, "realOrders": False,
        "persisted": False,
    }


def main():
    try:
        raw = sys.stdin.buffer.read(MAX_BYTES + 1)
        result = evaluate(decode(raw))
        sys.stdout.buffer.write(canonical(result) + b"\n")
        return 0
    except (ValueError, TypeError, KeyError, OverflowError, OSError, RecursionError):
        # No raw request content or internal exception in transport output.
        sys.stderr.write("pilot-request-rejected\n")
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
