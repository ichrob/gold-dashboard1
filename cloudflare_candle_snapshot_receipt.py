"""Offline full historical snapshot verification, using bounded R2 pages.

Source receipt must be computed independently on one consistent source
snapshot, not reconstructed from destination objects. No database/network
operations are performed here. Coverage is proof for that snapshot only;
writes occurring after it require a separately verified catch-up phase.
"""
import hashlib
from cloudflare_candle_delta import canonical
from cloudflare_candle_history_receipt import normalized_page
from cloudflare_candle_history_bundle import restore

class SnapshotReceipt:
    def __init__(self, snapshot_id, *, now):
        if not isinstance(snapshot_id, str) or not 0 < len(snapshot_id) <= 200:
            raise ValueError("invalid source snapshot identity")
        self.snapshot_id = snapshot_id
        self.now = now
        self._hash = hashlib.sha256()
        self.count = 0
        self.first = None
        self.last = None

    def add(self, rows):
        clean = normalized_page(rows, now=self.now, after=self.last)
        if not clean:
            raise ValueError("empty archive page")
        for row in clean:
            identity = (row["source_key"], row["open_time"], row["fingerprint"])
            if self.first is None:
                self.first = identity
            self.last = identity
            # Canonical ASCII JSON has escaped, not literal, newlines.
            self._hash.update(canonical(row).encode("ascii") + b"\n")
            self.count += 1

    def result(self):
        return dict(snapshotId=self.snapshot_id, count=self.count,
                    first=self.first, last=self.last,
                    sha256=self._hash.hexdigest())

def verify_snapshot(expected, pages, *, now):
    """Consume a streaming iterable of (manifest, compressed bytes)."""
    if (type(expected.get("count")) is not int or expected["count"] <= 0):
        raise ValueError("positive independently measured source count required")
    actual = SnapshotReceipt(expected["snapshotId"], now=now)
    for manifest, compressed in pages:
        rows = restore(manifest, compressed, now=now, after=actual.last)
        actual.add(rows)
        if actual.count > expected["count"]:
            raise ValueError("extra archive rows")
    if canonical(actual.result()) != canonical(expected):
        raise ValueError("incomplete or changed historical snapshot")
    return actual.result()
