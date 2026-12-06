"""Verify one stored external input against a supplied original paper checkpoint."""
import argparse
import gzip
import hashlib
import json
from pathlib import Path

from paper_offload_entry_pilot import MAX_BYTES, canonical, decode
from paper_offload_simulation_tick import advance_checked
import confirmed_scenario_shadow as shadow


def read_bytes(path, limit, compressed=False):
    with (gzip.open(path, "rb") if compressed else path.open("rb")) as source:
        data = source.read(limit + 1)
    if len(data) > limit:
        raise ValueError("oversized input")
    return data


def compare(sample, state, state_digest, profiles=None):
    if sample.get("scope") != "external-paper-comparison-v1":
        raise ValueError("wrong input type")
    bars = {frame: [json.loads(row) for row in sample["barRows"][frame]]
            for frame in ("1m", "5m", "15m")}
    request = dict(protocol="bob-paper-tick-v1", state=state, expectedStateDigest=state_digest,
                   bundle=dict(spots=sample["spots"], history=dict(bars_by_tf=bars)),
                   market=sample["market"], now=sample["now"])
    if state.get("version") == shadow.VERSION:
        if not isinstance(profiles, dict):
            raise ValueError("a contemporaneous original profile snapshot is required")
        request["profiles"] = profiles
    original = canonical(advance_checked(request))
    private_request = {**request, "state": json.loads(canonical(state))}
    optimized = canonical(advance_checked(private_request, reuse_signal_context=True, owned_state=True))
    if optimized != original:
        raise ValueError("model transition differs")
    return hashlib.sha256(original).hexdigest()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("sample_gzip", type=Path)
    parser.add_argument("checkpoint", type=Path, help="original JSON state")
    parser.add_argument("--sample-sha", required=True, help="SHA-256 of uncompressed sample")
    parser.add_argument("--state-sha", required=True, help="canonical SHA-256 of original state")
    parser.add_argument("--profiles", type=Path)
    args = parser.parse_args()
    raw = read_bytes(args.sample_gzip, 1024 * 1024, compressed=True)
    if hashlib.sha256(raw).hexdigest() != args.sample_sha:
        raise ValueError("external input digest mismatch")
    state = decode(read_bytes(args.checkpoint, MAX_BYTES))
    profiles = decode(read_bytes(args.profiles, MAX_BYTES)) if args.profiles else None
    result = compare(json.loads(raw), state, args.state_sha, profiles)
    print(json.dumps({"matched": True, "nextStateDigest": result, "persisted": False}))


if __name__ == "__main__":
    main()
