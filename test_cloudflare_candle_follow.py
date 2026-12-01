import json
import unittest
from unittest.mock import patch

from cloudflare_candle_delta import canonical, digest
from cloudflare_candle_follow import VerifiedWindowPublisher

KEY = "biquote/1m"


def bar(clock, close=2000):
    return dict(close=close, high=2002, instrument="XAU/USD", isOpen=False,
                low=1999, open=2000, openTime=clock, providerIsOpen=False,
                source="biquote · XAU/USD Broker/MT5")


class FakeD1:
    def __init__(self):
        self.rows = [bar(60000), bar(120000)]
        self.revision = 1
        self.methods = []
        self.bad_proof = False

    def head(self):
        return dict(revision=self.revision, digest=digest(self.rows),
                    row_count=len(self.rows), latest=self.rows[-1]["openTime"])

    def __call__(self, key, token, method, packet=None):
        self.methods.append(method)
        if method == "HEAD":
            return {k: self.head()[k] for k in ("revision", "digest")}
        if method == "GET":
            return dict(head=self.head(), rows=list(map(canonical, self.rows)))
        if method == "PUT":
            assert packet["revision"] == self.revision
            assert packet["previous"] == list(map(canonical, self.rows))
            self.rows = [json.loads(raw) for raw in packet["rows"]]
            self.revision += 1
            return self.head()
        if method == "POST":
            assert packet["revision"] == self.revision
            assert packet["digest"] == self.head()["digest"]
            rows = [dict(open_time=row["openTime"], payload=canonical(row))
                    for row in self.rows if row["openTime"] in packet["clocks"]]
            return dict(head=self.head(), rows=[] if self.bad_proof else rows)
        raise AssertionError(method)


class TestVerifiedWindowPublisher(unittest.TestCase):
    def setUp(self):
        self.d1 = FakeD1()
        self.publisher = VerifiedWindowPublisher("synthetic")
        mock = patch("cloudflare_candle_follow.exchange", self.d1)
        mock.start()
        self.addCleanup(mock.stop)

    def test_cached_unchanged_then_bounded_correction_and_retirement(self):
        self.publisher.publish(KEY, self.d1.rows)
        self.assertEqual(self.d1.methods, ["HEAD", "GET"])
        self.d1.methods.clear()
        self.publisher.publish(KEY, self.d1.rows)
        self.assertEqual(self.d1.methods, ["HEAD"])
        self.d1.methods.clear()
        result = self.publisher.publish(KEY, [bar(120000, 2001), bar(180000)])
        self.assertEqual(self.d1.methods, ["HEAD", "PUT", "POST"])
        self.assertEqual(result["verifiedClocks"], 3)
        self.assertEqual(result["revision"], 2)

    def test_readback_failure_invalidates_cache_and_retry_revalidates(self):
        self.publisher.publish(KEY, self.d1.rows)
        target = [bar(120000, 2001), bar(180000)]
        self.d1.bad_proof = True
        with self.assertRaises(ValueError):
            self.publisher.publish(KEY, target)
        self.d1.bad_proof = False
        self.d1.methods.clear()
        self.publisher.publish(KEY, target)
        self.assertEqual(self.d1.methods, ["HEAD", "GET"])

    def test_new_revision_cannot_reuse_cached_baseline(self):
        self.publisher.publish(KEY, self.d1.rows)
        self.d1.rows = [bar(120000), bar(180000)]
        self.d1.revision += 1
        self.d1.methods.clear()
        self.publisher.publish(KEY, self.d1.rows)
        self.assertEqual(self.d1.methods, ["HEAD", "GET"])

    def test_large_delta_fails_before_write(self):
        target = [bar(i * 60000) for i in range(1, 70)]
        with self.assertRaisesRegex(ValueError, "catch-up"):
            self.publisher.publish(KEY, target)
        self.assertEqual(self.d1.methods, ["HEAD", "GET"])
