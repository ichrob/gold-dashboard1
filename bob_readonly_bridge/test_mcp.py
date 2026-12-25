"""Run the actual MCP protocol with one synthetic or private authorized snapshot."""
import asyncio, json, os, sys
from pathlib import Path
from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client
async def run(path):
    env={"BOB_READONLY_SNAPSHOT":str(Path(path).resolve()),"PATH":os.environ.get("PATH","")}
    p=StdioServerParameters(command=sys.executable,args=[str(Path(__file__).with_name("mcp_server.py").resolve())],env=env)
    async with stdio_client(p) as (r,w):
        async with ClientSession(r,w) as session:
            await session.initialize(); names={t.name for t in (await session.list_tools()).tools}
            assert names=={"bob_readonly_summary","bob_readonly_catalog","bob_readonly_order_observations","bob_readonly_compare","bob_readonly_health"}
            async def call(name,args):
                result=await session.call_tool(name,args); assert not result.isError
                return result.structuredContent or json.loads(result.content[0].text)
            a=await call("bob_readonly_summary",{}); b=await call("bob_readonly_catalog",{}); c=await call("bob_readonly_order_observations",{})
            assert len(b["products"])==a["products"] and len(c["orders"])==a["orders"] and len(c["activities"])==a["activities"]
            assert all(p["tradeApproved"] is False for p in b["products"])
            assert c["realOrdersCreated"]==0
            d=await call("bob_readonly_compare",{"brokerOrderRef":"not-present","isin":"invalid","currency":"EUR","side":"BUY","quantity":"1","limit":"1"})
            assert d["state"]=="INVALID_REFERENCE"
            h=await call("bob_readonly_health",{});assert h["canSubmitOrder"] is False and h["brokerExecutionVerified"]==0
            z=await session.call_tool("place_order",{}); assert z.isError
            print(json.dumps({"mcpTools":len(names),"protocolChecks":"PASS","unknownOrderMethodRejected":True,"aggregate":a},sort_keys=True))
if __name__=="__main__": asyncio.run(run(sys.argv[1]))
