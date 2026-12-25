import asyncio
from importlib.util import find_spec
import json
from pathlib import Path
import sys
import tempfile
import unittest
import test_bob_read_evidence as fixtures


@unittest.skipUnless(find_spec("mcp"), "Optional MCP 1.29.0 not installed")
class MCPTransportTest(unittest.TestCase):
    def test_readonly_tools_and_summary(self):
        from mcp import ClientSession, StdioServerParameters
        from mcp.client.stdio import stdio_client
        fixture = fixtures.EvidenceTest()
        fixture.setUp()
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / "synthetic.json"
            path.write_text(json.dumps({"audit": fixture.audit, "bob": fixture.bob, "depot": fixture.depot}))
            server = Path(__file__).with_name("bob_read_evidence_mcp.py")

            def payload(response):
                self.assertFalse(response.isError)
                return response.structuredContent or json.loads(response.content[0].text)

            async def run():
                async with stdio_client(StdioServerParameters(command=sys.executable, args=[str(server), str(path)])) as (reader, writer):
                    async with ClientSession(reader, writer) as session:
                        await session.initialize()
                        tools = (await session.list_tools()).tools
                        self.assertEqual({t.name for t in tools}, {"bob_read_evidence_summary", "bob_read_evidence_product"})
                        self.assertTrue(all(t.annotations.readOnlyHint and not t.annotations.destructiveHint for t in tools))
                        report = payload(await session.call_tool("bob_read_evidence_summary", {}))
                        self.assertEqual(report["observedCurrencyCounts"], {"EUR": 1})
                        self.assertEqual(report["positions"]["noIsin"], 1)
                        product = payload(await session.call_tool("bob_read_evidence_product", {"isin": fixtures.ISIN}))["product"]
                        self.assertFalse(product["executableQuote"] or product["tradeApproved"])
                        missing = payload(await session.call_tool("bob_read_evidence_product", {"isin": "INVALID"}))
                        self.assertIsNone(missing["product"])

            asyncio.run(run())
