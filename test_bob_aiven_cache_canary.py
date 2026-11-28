import unittest
from unittest.mock import Mock, patch

from bob_aiven_cache_canary import probe
from bob_aiven_cache_factory import AggregateCache

ENV = {"BOB_AIVEN_CACHE_PROBE_ON_START": "1",
       "BOB_AIVEN_CACHE_PILOT_ENABLED": "1",
       "BOB_AIVEN_CACHE_PLAN_CONFIRMED": "free",
       "RENDER": "true"}


class AivenCanaryTests(unittest.TestCase):
    def test_disabled(self):
        for key in ENV:
            factory = Mock()
            self.assertEqual(probe({**ENV, key: "off"}, factory), "disabled")
            factory.assert_not_called()

    def test_success_and_closed(self):
        factory = Mock()
        cache = factory.return_value
        cache.put.return_value = True
        cache.get.return_value = {"total": 3, "complete": 2, "incomplete": 1}
        cache.remaining_ttl.return_value = 60
        self.assertEqual(probe(ENV, factory, lambda: "a"*64),
                         "synthetic-roundtrip-confirmed")
        cache.put.assert_called_once_with("a"*64, "synthetic-canary-v1",
                                         {"total": 3, "complete": 2, "incomplete": 1})
        cache.close.assert_called_once()

    def test_failed_steps(self):
        for stage, result, expected in [
            ("put", False, "write-not-confirmed"),
            ("get", None, "read-not-confirmed"),
            ("remaining_ttl", -1, "ttl-not-confirmed"),
            ("remaining_ttl", 61, "ttl-not-confirmed"),
        ]:
            factory = Mock()
            cache = factory.return_value
            cache.put.return_value = True
            cache.get.return_value = {"total": 3, "complete": 2, "incomplete": 1}
            cache.remaining_ttl.return_value = 60
            getattr(cache, stage).return_value = result
            self.assertEqual(probe(ENV, factory), expected)
            cache.close.assert_called_once()

    def test_exception_closed(self):
        factory = Mock()
        factory.return_value.put.side_effect = RuntimeError("secret")
        self.assertEqual(probe(ENV, factory), "internal-error")
        factory.return_value.close.assert_called_once()

    @patch("builtins.print")
    def test_redacted_write_failure_log(self, output):
        client = Mock()
        client.set.side_effect = TimeoutError("must-not-appear-in-log")
        cache = AggregateCache(client)
        self.assertEqual(probe(ENV, lambda env: cache), "write-not-confirmed")
        output.assert_called_once_with(
            "BOB_AIVEN_VALKEY_DIAGNOSIS category=network-timeout", flush=True
        )
        client.set.assert_called_once()
        client.close.assert_called_once()
