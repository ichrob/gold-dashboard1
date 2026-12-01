import unittest
from unittest.mock import patch, Mock

from bob_aiven_cache_factory import AggregateCache, create_aiven_aggregate_cache
from bob_free_research_cache import cache_key

HOST = "example.testproject.aivencloud.com"
DIGEST = "b" * 64
VALID = {"total": 3, "complete": 2, "incomplete": 1}
ENV = {
    "RENDER": "true",
    "BOB_AIVEN_CACHE_PILOT_ENABLED": "1",
    "BOB_AIVEN_CACHE_PLAN_CONFIRMED": "free",
    "BOB_AIVEN_CACHE_HOST": HOST,
    "BOB_AIVEN_CACHE_URI": f"valkeys://fake:synthetic%21@{HOST}:28173",
}


class AivenCacheTests(unittest.TestCase):
    @patch("bob_aiven_cache_factory._build_client")
    def test_disabled_or_bad_configuration_never_connects(self, build):
        variants = [
            {"BOB_AIVEN_CACHE_PILOT_ENABLED": "0"},
            {"BOB_AIVEN_CACHE_PLAN_CONFIRMED": "paid"},
            {"RENDER": "false"},
            {"BOB_AIVEN_CACHE_HOST": "evil.example"},
            {"BOB_AIVEN_CACHE_URI": f"valkey://fake:fake@{HOST}:28173"},
            {"BOB_AIVEN_CACHE_URI": f"rediss://fake:fake@{HOST}:28173?ssl_cert_reqs=none"},
            {"BOB_AIVEN_CACHE_URI": f"rediss://fake:fake@{HOST}:28173/1"},
            {"BOB_AIVEN_CACHE_URI": "rediss://fake:fake@other.aivencloud.com:28173"},
            {"BOB_AIVEN_CACHE_URI": f"rediss://fake@{HOST}:28173"},
            {"BOB_AIVEN_CACHE_URI": f"rediss://fake:fake@{HOST}:99999"},
        ]
        for override in variants:
            self.assertIsNone(create_aiven_aggregate_cache({**ENV, **override}).get(DIGEST, "v1"))
        self.assertIsNone(create_aiven_aggregate_cache({}).get(DIGEST, "v1"))
        build.assert_not_called()

    @patch("bob_aiven_cache_factory._build_client")
    def test_lazy_client_and_valid_roundtrip(self, build):
        client = build.return_value
        client.set.return_value = True
        cache = create_aiven_aggregate_cache(ENV)
        build.assert_called_once_with(HOST, 28173, "fake", "synthetic!")
        client.getrange.assert_not_called()
        self.assertTrue(cache.put(DIGEST, "v1", VALID))
        client.getrange.return_value = client.set.call_args.args[1]
        self.assertEqual(cache.get(DIGEST, "v1"), VALID)

    @patch("bob_aiven_cache_factory._build_client")
    def test_nonaggregate_values_rejected(self, build):
        client = build.return_value
        cache = create_aiven_aggregate_cache(ENV)
        for bad in ({"raw": "example"}, {**VALID, "extra": 0},
                    {**VALID, "total": 4}, {**VALID, "incomplete": True},
                    {"total": -1, "complete": -1, "incomplete": 0}):
            self.assertFalse(cache.put(DIGEST, "v1", bad))
        client.set.assert_not_called()
        import json
        client.getrange.return_value = json.dumps({
            "key": cache_key(DIGEST, "v1"), "summary": {"raw": "example"}
        }).encode()
        self.assertIsNone(cache.get(DIGEST, "v1"))

    @patch("bob_aiven_cache_factory._build_client", side_effect=ImportError)
    def test_dependency_failure_is_miss(self, build):
        cache = create_aiven_aggregate_cache(ENV)
        self.assertIsNone(cache.get(DIGEST, "v1"))
        self.assertFalse(cache.put(DIGEST, "v1", VALID))

    @patch("bob_aiven_cache_factory._build_client")
    def test_provider_failure_is_miss(self, build):
        build.return_value.getrange.side_effect = TimeoutError
        build.return_value.set.side_effect = TimeoutError
        cache = create_aiven_aggregate_cache(ENV)
        self.assertIsNone(cache.get(DIGEST, "v1"))
        self.assertFalse(cache.put(DIGEST, "v1", VALID))


    @patch("bob_aiven_cache_factory._build_client")
    def test_configuration_diagnostic_without_network(self, build):
        for override, category in [
            ({"BOB_AIVEN_CACHE_URI": ""}, "uri-missing"),
            ({"BOB_AIVEN_CACHE_HOST": "invalid"}, "invalid-host"),
            ({"BOB_AIVEN_CACHE_URI": f"valkey://u:p@{HOST}:123"}, "invalid-tls-scheme"),
            ({"BOB_AIVEN_CACHE_URI": "rediss://u:p@other.aivencloud.com:123"}, "host-mismatch"),
            ({"BOB_AIVEN_CACHE_URI": f"rediss://{HOST}:123"}, "credentials-missing"),
        ]:
            cache = create_aiven_aggregate_cache({**ENV, **override})
            self.assertFalse(cache.put(DIGEST, "v1", VALID))
            self.assertEqual(cache.last_write_status, category)
        build.assert_not_called()

    @patch("bob_aiven_cache_factory._build_client")
    def test_observes_single_write_without_exposing_exception(self, build):
        import ssl
        client = build.return_value
        wrapped = ConnectionError("private-service-uri")
        wrapped.__cause__ = ssl.SSLCertVerificationError("private-certificate")
        client.set.side_effect = wrapped
        cache = create_aiven_aggregate_cache(ENV)
        self.assertFalse(cache.put(DIGEST, "v1", VALID))
        self.assertEqual(cache.last_write_status, "tls-verification-failed")
        client.set.assert_called_once()
        client.getrange.assert_not_called()
        client.ttl.assert_not_called()
        client.set.side_effect = TimeoutError("secret")
        self.assertFalse(cache.put(DIGEST, "v1", VALID))
        self.assertEqual(cache.last_write_status, "network-timeout")
        client.set.side_effect = None
        client.set.return_value = True
        self.assertTrue(cache.put(DIGEST, "v1", VALID))
        self.assertEqual(cache.last_write_status, "write-confirmed")


if __name__ == "__main__":
    unittest.main()
