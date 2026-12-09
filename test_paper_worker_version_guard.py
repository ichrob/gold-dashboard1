"""Private adapter version guard tests; provider metadata itself needs live proof."""
import importlib.util
from pathlib import Path
import sys
from types import SimpleNamespace
import unittest
from unittest.mock import patch


VERSION = "11111111-2222-4333-8444-555555555555"
OTHER = "aaaaaaaa-bbbb-4ccc-8ddd-eeeeeeeeeeee"


class Response:
    def __init__(self, body, status=200, headers=None):
        self.body = body
        self.status = status
        self.headers = headers or {}


class Request:
    method = "POST"
    url = "https://model.internal/transition"

    def __init__(self, version=None):
        self.headers = {} if version is None else {"X-Bob-Model-Version": version}
        self.reads = 0

    async def text(self):
        self.reads += 1
        return '{"snapshot":"synthetic"}'


class PrivateWorkerVersionGuard(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        # Import the actual adapter, with only the Cloudflare SDK boundary
        # substituted. No networking, database access, orders or provider calls.
        stub = SimpleNamespace(Response=Response, WorkerEntrypoint=object, DurableObject=object)
        path = Path(__file__).resolve().parent / "ops/paper-shadow/paper_worker.py"
        spec = importlib.util.spec_from_file_location("paper_worker_version_test", path)
        module = importlib.util.module_from_spec(spec)
        with patch.dict(sys.modules, {"workers": stub}):
            spec.loader.exec_module(module)
        self.worker = module.Default()
        self.compute = module.ShadowModelCompute()

    def bind(self, provider_version=None, compute_version=None):
        from unittest.mock import Mock
        namespace = Mock()
        namespace.idFromName.return_value = "synthetic-only"
        namespace.get.return_value = self.compute
        meta = {"CF_VERSION_METADATA": SimpleNamespace(id=provider_version)} if provider_version else {}
        self.worker.env = SimpleNamespace(SHADOW_COMPUTE=namespace, **meta)
        self.compute.env = (SimpleNamespace(CF_VERSION_METADATA=SimpleNamespace(id=compute_version or provider_version))
                            if provider_version or compute_version else SimpleNamespace())
        return namespace

    async def test_wrong_and_missing_metadata_do_not_read_body_or_compute(self):
        for env in (SimpleNamespace(),
                    SimpleNamespace(CF_VERSION_METADATA=SimpleNamespace(id=OTHER))):
            with self.subTest(env=env):
                self.worker.env = env
                request = Request(VERSION)
                with patch.object(self.compute, "transition") as compute:
                    response = await self.worker.fetch(request)
                    self.assertEqual(response.status, 409)
                    self.assertEqual(request.reads, 0)
                    compute.assert_not_called()

    async def test_pinned_runtime_echoes_provider_id_and_legacy_stays_unpinned(self):
        for expected in (VERSION, None):
            with self.subTest(expected=expected):
                namespace = self.bind(VERSION if expected else None)
                request = Request(expected)
                with patch.object(self.compute, "transition", return_value="{}") as compute:
                    response = await self.worker.fetch(request)
                    self.assertEqual(response.status, 200)
                    self.assertEqual(request.reads, 1)
                    compute.assert_called_once_with("synthetic", None)
                    self.assertEqual(response.headers.get("X-Bob-Model-Version"), expected)
                    self.assertEqual(response.headers.get("X-Bob-Shadow-Compute"), "sqlite-do-v1")
                    namespace.idFromName.assert_called_once_with("shadow-model-compute-v1")
                    namespace.get.assert_called_once_with("synthetic-only")

    async def test_missing_compute_binding_never_reads_or_computes(self):
        self.worker.env = SimpleNamespace(CF_VERSION_METADATA=SimpleNamespace(id=VERSION))
        for expected in (VERSION, None):
            with self.subTest(expected=expected):
                request = Request(expected)
                with patch.object(self.compute, "transition") as compute:
                    response = await self.worker.fetch(request)
                    self.assertEqual(response.status, 503)
                    self.assertEqual(request.reads, 0)
                    compute.assert_not_called()

    async def test_independent_compute_version_guard(self):
        self.bind(VERSION, OTHER)
        request = Request(VERSION)
        with patch.object(self.compute, "transition") as compute:
            response = await self.worker.fetch(request)
            self.assertEqual(response.status, 409)
            self.assertEqual(request.reads, 0)
            compute.assert_not_called()


if __name__ == "__main__":
    unittest.main()
