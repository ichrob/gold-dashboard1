"""Bounded HTTP JSON body egress counters; no DB, timer, or network calls.

Counts only fully written JSON response bodies, not headers, partial responses,
external uploads, or billed egress. Paths are mapped to fixed categories.
"""
import json
import threading
import time
from urllib.parse import urlsplit

ROUTES = frozenset({
    "/health", "/status-overview", "/simulation-status",
    "/android-diagnostic-status", "/push-delivery-history",
    "/market-candles/write", "/selection", "/background",
    "/research-enhancement/read", "/research-video/evidence",
    "/decision-audit/write", "/weekend-archive/write",
    "/strategy-lab/write", "/snaptrade-settings/state-save",
    "/android-remote",
    "/risk-paper", "/signal-history", "/android-read-status",
    "/storage-health", "/research-status", "/diagnostics",
    "/comparison-status", "/trade-status", "/product-audit",
    "/candidate-proofs", "/monitor-status", "/vapid-public-key",
    "/intraday-research/handset", "/phone-access", "/remote-push",
    "/device-receipt", "/diagnostic-history", "/self-heal-events/read",
    "/self-heal-events/write", "/ranking-learning/control",
    "/precision-learning/control", "/rule-learning/read",
    "/rule-learning/rollback", "/email-import/receive", "/email-import/read",
    "/android-workflow-plan", "/android-diagnostics", "/android-observations",
    "/list-correction", "/broker-venue/write", "/candidate-proof/write",
    "/improvement/read", "/real-trades/read", "/real-trades/write",
    "/real-trades/curve", "/real-trades/risk", "/real-trades/confirm-sale",
    "/decision-audit/read", "/market-validations/read", "/market-validations/write",
    "/research-transcript/read", "/youtube-feed/read", "/youtube-feed/write",
    "/weekend-archive/read", "/intraday-research/read", "/strategy-lab/read",
    "/market-candles/read", "/market-spots/read", "/market-spots/write",
    "/snaptrade-settings/read", "/snaptrade-settings/save",
    "/snaptrade-settings/delete", "/snaptrade-settings/state-read",
    "/archive-connection/storage", "/auth-recovery/state", "/auth-recovery/issue",
    "/auth-recovery/reset", "/auth-recovery/cancel", "/auth-session/create",
    "/auth-session/check", "/auth-session/revoke", "/subscribe", "/preferences",
    "/unsubscribe", "/test-background", "/monitor", "/send",
})


class EgressCounter:
    def __init__(self, routes=ROUTES):
        self._routes = frozenset(routes)
        self._lock = threading.Lock()
        self._hour = None
        self._counts = {}

    def record(self, path, length, now=None):
        hour = int(time.time() if now is None else now) // 3600
        route = urlsplit(path).path
        route = route if route in self._routes else "other"
        if type(length) is not int or length < 0:
            return None
        with self._lock:
            report = None
            if self._hour is None:
                self._hour = hour
            elif hour > self._hour:
                report = {"utcHour": self._hour, "routes": self._counts}
                self._hour, self._counts = hour, {}
            count = self._counts.setdefault(route, [0, 0])
            count[0] += 1
            count[1] += length
            return report


_counter = EgressCounter()


def record_response(path, length):
    """Best effort; instrumentation must not change the HTTP result."""
    try:
        report = _counter.record(path, length)
        if report is not None:
            print("BOB_JSON_EGRESS " + json.dumps(report, separators=(",", ":")), flush=True)
    except Exception:
        # No request path, payload, or exception details are retained.
        pass
