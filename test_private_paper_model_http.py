import asyncio
import importlib.util
import json
import sys
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import confirmed_scenario_shadow as shadow
import independent_intraday_paper as intraday
from paper_offload_entry_pilot import canonical, digest
from test_independent_intraday_paper import fixture, next_spot, NOW


class Reply:
    def __init__(self, body, status=200, headers=None):
        self.body, self.status = body, status
        self.headers = headers or {}


def invoke(packet, method="POST"):
    path = Path(__file__).parent / "ops/paper-shadow/paper_worker.py"
    spec = importlib.util.spec_from_file_location("ci_private_model", path)
    module = importlib.util.module_from_spec(spec)
    with patch.dict(sys.modules, workers=SimpleNamespace(Response=Reply, WorkerEntrypoint=object, DurableObject=object)):
        spec.loader.exec_module(module)
    async def text():
        return json.dumps(packet)
    request = SimpleNamespace(method=method, url="https://model.internal/transition",
                              headers={}, text=text)
    compute = module.ShadowModelCompute()
    compute.env = SimpleNamespace()
    router = module.Default()
    router.env = SimpleNamespace(SHADOW_COMPUTE=SimpleNamespace(
        idFromName=lambda _: "synthetic", get=lambda _: compute))
    return asyncio.run(router.fetch(request))


class PrivateModelHttpTests(unittest.TestCase):
    def test_fresh_model_then_saved_predecessor(self):
        bundle, market = fixture()
        for model in (shadow, intraday):
            extra = {"profiles": {}} if model is shadow else {}
            state = model.advance(model.seed(NOW-30_000), bundle, market, NOW, **extra)
            saved = None
            for at in (NOW+30_000, NOW+60_000):
                sample = next_spot(bundle, at, bundle["spots"]["xaus"])
                req = dict(protocol="bob-paper-tick-v1", state=state, expectedStateDigest=digest(state),
                           now=at, bundle=sample, market=market, **extra)
                envelope = {"snapshot": canonical(req).decode()}
                if saved is not None:
                    envelope["saved"] = saved
                reply = invoke(envelope)
                self.assertEqual(reply.status, 200)
                self.assertEqual(reply.headers.get('X-Bob-Shadow-Compute'), 'sqlite-do-v1')
                answer = json.loads(reply.body)
                saved = answer["stateJson"]
                state = model.advance(state, sample, market, at, **extra)
                self.assertEqual(answer["nextStateDigest"], digest(state))
                self.assertEqual(json.loads(saved), state)
            self.assertEqual(invoke({"snapshot": envelope["snapshot"], "saved": saved}).status, 422)

    def test_private_fetch_rejects_unexpected_envelope(self):
        self.assertEqual(invoke({}, "GET").status, 404)
        self.assertEqual(invoke({"extra": True}).status, 400)
