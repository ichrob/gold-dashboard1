"""Opt-in preparation for a regular, revision-bound D1 candle publisher.

No runtime hook, dual writer or production activation. A full independent
GET establishes the baseline. Later deltas verify affected clocks and the
new head in one bounded D1 read batch, relying on the existing atomic CAS
contract for unchanged clocks. A failure invalidates the cached snapshot.
"""
import json
import threading

from candle_reliability import FRAMES, validated
from cloudflare_candle_delta import canonical, digest
from cloudflare_candle_publish import exchange


class VerifiedWindowPublisher:
    def __init__(self, token):
        self._token = token
        self._snapshots = {}
        self._lock = threading.Lock()

    @staticmethod
    def _identity(head):
        revision, fingerprint = head["revision"], head["digest"]
        if (type(revision) is not int or revision < 1 or
                not isinstance(fingerprint, str) or len(fingerprint) != 64 or
                any(c not in "0123456789abcdef" for c in fingerprint)):
            raise ValueError("Invalid D1 head")
        return revision, fingerprint

    @classmethod
    def _check_head(cls, head, identity, rows):
        if (cls._identity(head) != identity or
                head["row_count"] != len(rows) or
                head["latest"] != rows[-1]["openTime"]):
            raise ValueError("D1 head differs from expected snapshot")

    def publish(self, key, rows):
        if key not in {"biquote/" + frame for frame in FRAMES}:
            raise ValueError("Unsupported checkpoint source")
        rows = validated(key, rows)
        if not rows:
            raise ValueError("Empty checkpoint")
        target = digest(rows)
        wire = tuple(canonical(row) for row in rows)
        with self._lock:
            try:
                head = exchange(key, self._token, "HEAD")
                if head is None:
                    raise ValueError("Existing independently verified bootstrap required")
                identity = self._identity(head)
                cached = self._snapshots.get(key)
                if cached is not None and cached[0] == identity:
                    previous = cached[1]
                else:
                    saved = exchange(key, self._token, "GET")
                    previous = tuple(saved["rows"])
                    decoded = validated(key, [json.loads(raw) for raw in previous])
                    if (not decoded or tuple(map(canonical, decoded)) != previous or
                            digest(decoded) != identity[1]):
                        raise ValueError("Invalid D1 baseline")
                    self._check_head(saved["head"], identity, decoded)
                if previous == wire:
                    self._snapshots[key] = (identity, wire)
                    return {"revision": identity[0], "digest": target,
                            "rows": len(rows), "status": "unchanged-verified"}
                if target == identity[1]:
                    raise ValueError("Same digest with different canonical rows")
                old = {json.loads(raw)["openTime"]: raw for raw in previous}
                new = {row["openTime"]: raw for row, raw in zip(rows, wire)}
                clocks = sorted(clock for clock in old.keys() | new.keys()
                                if old.get(clock) != new.get(clock))
                if not 1 <= len(clocks) <= 64:
                    raise ValueError("Delta requires separate bounded catch-up")
                expected = (identity[0] + 1, target)
                ack = exchange(key, self._token, "PUT", {
                    "revision": identity[0], "previous": list(previous),
                    "rows": list(wire)})
                self._check_head(ack, expected, rows)
                proof = exchange(key, self._token, "POST", {
                    "revision": expected[0], "digest": target, "clocks": clocks})
                self._check_head(proof["head"], expected, rows)
                wanted = [{"open_time": c, "payload": new[c]}
                          for c in clocks if c in new]
                if proof["rows"] != wanted:
                    raise ValueError("Independent delta readback differs")
                self._snapshots[key] = (expected, wire)
                return {"revision": expected[0], "digest": target,
                        "rows": len(rows), "verifiedClocks": len(clocks),
                        "status": "delta-verified"}
            except Exception:
                self._snapshots.pop(key, None)
                raise
