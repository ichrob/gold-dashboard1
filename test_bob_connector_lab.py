"""Synthetic regression tests; no external services are contacted."""
import ast
import asyncio
import json
import os
import socket
import subprocess
import sys
import unittest
from pathlib import Path
from unittest.mock import patch
from importlib.metadata import PackageNotFoundError

import bob_connector_lab as lab

HERE = Path(__file__).resolve().parent


class ContractTests(unittest.TestCase):
    def test_boundary(self):
        result = lab.status()
        self.assertFalse(result["brokerConnected"])
        self.assertFalse(result["liveOrdersEnabled"])
        self.assertEqual(result["realOrders"], 0)
        self.assertFalse(result["productionStrategyExecuted"])

    def test_catalog_copies(self):
        result = lab.catalog()
        result["products"][0]["currency"] = "USD"
        self.assertEqual(lab.catalog()["products"][0]["currency"], "EUR")

    def test_exact_currency_map(self):
        eur = lab.map_identity("FIXTURE-EUR", "DE0000000000", "EUR")
        chf = lab.map_identity("FIXTURE-CHF", "XXTEST000001", "CHF")
        self.assertEqual((eur["currency"], chf["currency"]), ("EUR", "CHF"))

    def test_mismatch_rejected(self):
        for identity in (("FIXTURE-EUR", "DE0000000000", "CHF"),
                         ("FIXTURE-CHF", "DE0000000000", "EUR"),
                         ("100000", "DE0000000000", "EUR"),
                         (True, "DE0000000000", "EUR")):
            with self.subTest(identity=identity), self.assertRaises(ValueError):
                lab.map_identity(*identity)

    def test_sdk_absent(self):
        with patch.object(lab, "version", side_effect=PackageNotFoundError):
            self.assertEqual(lab.sdk_status()["status"], "NOT_INSTALLED")

    def test_sdk_wrong_pin(self):
        with patch.object(lab, "version", return_value="0.0"):
            self.assertEqual(lab.sdk_status()["status"], "VERSION_MISMATCH")

    def test_sdk_metadata_is_not_runtime(self):
        with patch.object(lab, "version", return_value=lab.SDK_PIN):
            r = lab.sdk_status()
            self.assertEqual(r["status"], "PIN_METADATA_PRESENT")
            self.assertEqual(r["runtimeCompatibility"], "NOT_TESTED")

    def test_pin_matches_bob(self):
        self.assertIn("degiro-connector==" + lab.SDK_PIN,
                      (HERE / "requirements-degiro.txt").read_text())

    def test_eight_classic_labels_match_bob(self):
        tree = ast.parse((HERE / "paper_classic_accounts.py").read_text())
        tuples = {}
        for node in tree.body:
            if isinstance(node, ast.Assign) and isinstance(node.targets[0], ast.Name):
                name = node.targets[0].id
                if name in {"REPEAT_PROFILES", "CONTINUATION_PROFILES"}:
                    tuples[name] = ast.literal_eval(node.value)
        self.assertEqual(lab.PROFILES[:-1],
                         tuples["REPEAT_PROFILES"] + tuples["CONTINUATION_PROFILES"])

    def test_target(self):
        r = lab.replay("target", "trend800nov")
        self.assertEqual((r["buyPaper"], r["sellPaper"], r["openQuantityPaper"]), (1, 1, 0))
        self.assertGreater(r["paperEquityEur"], 100)

    def test_stop_gap(self):
        r = lab.replay("stop_gap", "trend800nov")
        self.assertEqual(r["sellPaper"], 1)
        self.assertLess(r["paperEquityEur"], 100)

    def test_trailing(self):
        r = lab.replay("trailing", "trend800nov")
        self.assertGreater(r["trailPaper"], 0)
        self.assertEqual(r["openQuantityPaper"], 0)

    def test_stale(self):
        r = lab.replay("stale", "trend800nov")
        self.assertTrue(r["blocked"])
        self.assertEqual(r["journal"], [])

    def test_invalid_routes(self):
        for s, p in (("live_order", "trend800nov"), ("target", "realAccount")):
            with self.assertRaises(ValueError):
                lab.replay(s, p)

    def test_repeat_and_independent_labels(self):
        a = lab.replay("target", "trend800nov")
        b = lab.replay("target", "aurum_fixture")
        self.assertEqual(a["journal"], b["journal"])
        self.assertNotEqual(a["profile"], b["profile"])
        a["journal"][0]["event"]["quantity"] = 999
        self.assertNotEqual(a["journal"], lab.replay("target", "trend800nov")["journal"])

    def test_matrix(self):
        matrix = lab.matrix()
        self.assertEqual(matrix["count"], 36)
        self.assertEqual(len({(r["profile"], r["scenario"]) for r in matrix["runs"]}), 36)
        self.assertTrue(all(r["realOrders"] == 0 and r["openQuantityPaper"] == 0
                            for r in matrix["runs"]))

    def test_no_network_in_fixture(self):
        with patch.object(socket.socket, "connect", side_effect=AssertionError("network")), \
             patch.object(socket, "getaddrinfo", side_effect=AssertionError("network")), \
             patch.object(subprocess, "Popen", side_effect=AssertionError("child process")):
            self.assertEqual(lab.matrix()["count"], 36)

    def test_audit_guard_blocks_socket_and_child_process(self):
        setup = ("import sys,socket,subprocess;"
                 "from bob_connector_lab_mcp import deny_external;"
                 "sys.addaudithook(deny_external);")
        actions = ("socket.getaddrinfo('example.invalid',80)",
                   "socket.socket().connect(('127.0.0.1', 1))",
                   "socket.socket().bind(('127.0.0.1', 0))",
                   "subprocess.Popen([sys.executable, '-c', 'pass'])")
        for action in actions:
            with self.subTest(action=action):
                r = subprocess.run([sys.executable, "-c", setup + action], cwd=HERE,
                                   capture_output=True, text=True, timeout=10)
                self.assertNotEqual(r.returncode, 0)
                self.assertIn("external communication denied", r.stderr)


class ActualMCPTests(unittest.TestCase):
    def test_stdio_initialize_list_and_calls(self):
        async def check():
            from mcp import ClientSession, StdioServerParameters
            from mcp.client.stdio import stdio_client
            params = StdioServerParameters(command=sys.executable,
                                          args=[str(HERE / "bob_connector_lab_mcp.py")],
                                          cwd=HERE, env={"PYTHONDONTWRITEBYTECODE": "1"})
            async with stdio_client(params) as (reader, writer):
                async with ClientSession(reader, writer) as session:
                    init = await session.initialize()
                    self.assertEqual(init.serverInfo.name, "bob-connector-offline-lab")
                    tools = await session.list_tools()
                    self.assertEqual({t.name for t in tools.tools},
                                     {"bob_lab_status", "bob_lab_catalog", "bob_lab_replay", "bob_lab_matrix",
                                      "bob_lab_sdk_model_probe", "bob_lab_order_preparation",
                                      "bob_lab_automatic_paper_order"})
                    for t in tools.tools:
                        self.assertTrue(t.annotations.readOnlyHint)
                        self.assertFalse(t.annotations.openWorldHint)
                    async def call(name, args=None):
                        result = await session.call_tool(name, args or {})
                        self.assertFalse(result.isError, result)
                        return result.structuredContent or json.loads(result.content[0].text)
                    status = await call("bob_lab_status")
                    self.assertEqual(status["realOrders"], 0)
                    self.assertEqual(len((await call("bob_lab_catalog"))["products"]), 2)
                    result = await call("bob_lab_replay", {"scenario": "target", "profile": "ema3000nov"})
                    self.assertEqual((result["buyPaper"], result["sellPaper"]), (1, 1))
                    self.assertEqual((await call("bob_lab_matrix"))["count"], 36)
                    probe = await call("bob_lab_sdk_model_probe")
                    self.assertFalse(probe["accountConnected"])
                    self.assertFalse(probe["clientCreated"])
                    self.assertEqual(probe["realOrders"], 0)
                    if os.environ.get("BOB_REQUIRE_CONNECTOR_SDK") == "1":
                        self.assertEqual(probe["status"], "MODEL_FIXTURE_PASSED", probe)
                        self.assertEqual(len(probe["models"]), 3)
                        print("BOB_SDK_MODEL_PROOF " + json.dumps(probe, sort_keys=True))
                    elif status["sdk"]["installedVersion"] is None:
                        self.assertEqual(probe["status"], "NOT_INSTALLED")
                    else:
                        self.assertIn(probe["status"], {"MODEL_FIXTURE_PASSED",
                            "VERSION_MISMATCH", "MODEL_IMPORT_OR_VALIDATION_FAILED",
                            "MODEL_VALIDATION_FAILED"})
                    prep = await call("bob_lab_order_preparation")
                    paper = await call("bob_lab_automatic_paper_order", {"outcome": "FILLED"})
                    self.assertEqual(paper["contract"], prep["contract"])
                    self.assertEqual(paper["paperFilledQuantity"], 1)
                    self.assertEqual(paper["realOrders"], 0)
                    self.assertEqual((await call("bob_lab_automatic_paper_order", {"outcome": "UNKNOWN"}))["paperFilledQuantity"], 0)
                    for name, args in (("bob_lab_automatic_paper_order", {"outcome": "LIVE"}),
                                       ("confirm_order", {}),
                                       ("bob_lab_replay", {"scenario": "live", "profile": "ema3000nov"}),
                                       ("bob_lab_replay", {"scenario": "target", "profile": "liveAccount"})):
                        bad = await session.call_tool(name, args)
                        self.assertTrue(bad.isError)
        asyncio.run(asyncio.wait_for(check(), 30))


if __name__ == "__main__":
    unittest.main()
