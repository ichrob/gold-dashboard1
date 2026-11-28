import unittest
from unittest.mock import patch

from bob_render_cache_factory import create_research_cache

DIGEST = "a" * 64
HOST = "red-abcdefghijklmnop"
CONFIG = {
    "RENDER": "true",
    "BOB_RESEARCH_CACHE_ENABLED": "1",
    "BOB_RESEARCH_CACHE_RESOURCE_ID": HOST,
    "BOB_RESEARCH_CACHE_INTERNAL_URL": f"redis://{HOST}:6379",
}


class RenderCacheFactoryTests(unittest.TestCase):
    @patch("bob_render_cache_factory._build_client")
    def test_default_and_invalid_configuration_never_construct_client(self, build):
        for override in (
            {"BOB_RESEARCH_CACHE_ENABLED": "0"},
            {"RENDER": "false"},
            {"BOB_RESEARCH_CACHE_RESOURCE_ID": "localhost"},
            {"BOB_RESEARCH_CACHE_INTERNAL_URL": "redis://evil.example:6379"},
            {"BOB_RESEARCH_CACHE_INTERNAL_URL": f"redis://{HOST}:6379?socket_timeout=60"},
            {"BOB_RESEARCH_CACHE_INTERNAL_URL": f"redis://other@{HOST}:6379"},
            {"BOB_RESEARCH_CACHE_INTERNAL_URL": f"redis://{HOST}:6380"},
        ):
            cache = create_research_cache({**CONFIG, **override})
            self.assertIsNone(cache.get(DIGEST, "v1"))
        self.assertIsNone(create_research_cache({}).get(DIGEST, "v1"))
        build.assert_not_called()

    @patch("bob_render_cache_factory._build_client")
    def test_internal_client_is_lazy(self, build):
        client = build.return_value
        client.getrange.return_value = b""
        cache = create_research_cache(CONFIG)
        build.assert_called_once_with(HOST)
        client.getrange.assert_not_called()
        self.assertIsNone(cache.get(DIGEST, "v1"))
        client.getrange.assert_called_once()

    @patch("bob_render_cache_factory._build_client", side_effect=ImportError)
    def test_missing_dependency_is_miss(self, build):
        cache = create_research_cache(CONFIG)
        self.assertIsNone(cache.get(DIGEST, "v1"))
        self.assertFalse(cache.put(DIGEST, "v1", {}))


if __name__ == "__main__":
    unittest.main()
