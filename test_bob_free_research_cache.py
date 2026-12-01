import unittest

from bob_free_research_cache import (
    MAX_VALUE_BYTES, TTL_SECONDS, ResearchSummaryCache, cache_key,
)


class FakeClient:
    def __init__(self):
        self.data = {}
        self.ttl = None
        self.fail = False

    def getrange(self, key, start, end):
        if self.fail:
            raise TimeoutError()
        value = self.data.get(key, b"")
        return value[start:end + 1]

    def set(self, key, value, *, ex):
        if self.fail:
            raise TimeoutError()
        self.ttl = ex
        self.data[key] = value
        return True


class ResearchSummaryCacheTests(unittest.TestCase):
    def setUp(self):
        self.client = FakeClient()
        self.cache = ResearchSummaryCache(self.client)
        self.digest = "a" * 64

    def test_disabled_and_miss(self):
        self.assertIsNone(ResearchSummaryCache().get(self.digest, "v1"))
        self.assertFalse(ResearchSummaryCache().put(self.digest, "v1", {}))
        self.assertIsNone(self.cache.get(self.digest, "v1"))

    def test_roundtrip_and_version_isolation(self):
        self.assertTrue(self.cache.put(self.digest, "v1", {"count": 3}))
        self.assertEqual(self.cache.get(self.digest, "v1"), {"count": 3})
        self.assertEqual(self.client.ttl, TTL_SECONDS)
        self.assertIsNone(self.cache.get(self.digest, "v2"))
        self.assertIsNone(self.cache.get("b" * 64, "v1"))

    def test_failure_is_miss(self):
        self.client.fail = True
        self.assertIsNone(self.cache.get(self.digest, "v1"))
        self.assertFalse(self.cache.put(self.digest, "v1", {}))

    def test_oversize_and_nonfinite_not_written(self):
        self.assertFalse(self.cache.put(self.digest, "v1", {"x": "x" * MAX_VALUE_BYTES}))
        self.assertFalse(self.cache.put(self.digest, "v1", {"x": float("nan")}))
        self.assertEqual(self.client.data, {})

    def test_malformed_or_wrong_identity_is_miss(self):
        key = cache_key(self.digest, "v1")
        for raw in (b"not-json", b'{"key":"wrong","summary":{}}',
                    b"x" * (MAX_VALUE_BYTES + 1), "not-bytes"):
            self.client.data[key] = raw
            self.assertIsNone(self.cache.get(self.digest, "v1"))

    def test_invalid_keys(self):
        for digest, version in (("private data", "v1"), (self.digest, "a:b"),
                                (self.digest, "")):
            with self.assertRaises(ValueError):
                cache_key(digest, version)


if __name__ == "__main__":
    unittest.main()
