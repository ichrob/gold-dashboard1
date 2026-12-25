"""Actual stdio transport with synthetic market/order records and corrupt input."""
import asyncio,json,os,sys,tempfile
from pathlib import Path
from mcp import ClientSession,StdioServerParameters
from mcp.client.stdio import stdio_client
from test_bridge import fixture,STAMP,BEFORE

async def run():
    with tempfile.TemporaryDirectory() as d:
        p=Path(d)/"fixture.json"
        def write(doc):
            q=p.with_suffix(".tmp");q.write_text(json.dumps(doc));os.replace(q,p)
        f=fixture();write(f)
        params=StdioServerParameters(command=sys.executable,args=[str(Path(__file__).with_name("mcp_server.py").resolve())],env={"BOB_READONLY_SNAPSHOT":str(p),"PATH":os.environ["PATH"]})
        async with stdio_client(params) as (r,w):
            async with ClientSession(r,w) as session:
                await session.initialize()
                async def read():
                    x=await session.call_tool("bob_readonly_health",{});assert not x.isError
                    return x.structuredContent or json.loads(x.content[0].text)
                h=await read();assert h["state"]=="OBSERVATIONS_AVAILABLE" and h["transition"]["baseline"]=="NONE"
                g=fixture();g["snaptrade"]["orders"]=[];g["snaptrade"]["ordersFetchedAt"]="2026-12-25T10:00:01Z";g["fetchedAt"]="2026-12-25T10:00:01Z";write(g)
                h=await read();assert h["transition"]["noLongerObserved"]==1 and h["brokerExecutionVerified"]==0
                # Repeat same read: stable observation, not a new execution or event.
                h2=await read();assert h2["transition"]==h["transition"] and h2["realOrdersCreated"]==0
                p.write_text("{")
                h=await read();assert h["state"]=="SNAPSHOT_UNAVAILABLE_OR_REJECTED"
                bad=fixture();bad["audit"]["lastCheckedAt"]=BEFORE;write(bad)
                h=await read();assert h["state"]=="SNAPSHOT_UNAVAILABLE_OR_REJECTED"
                write(g);h=await read();assert h["state"]=="OBSERVATIONS_AVAILABLE"
                for name in ("place_order","confirm_order","cancel_order","modify_order"):
                    assert (await session.call_tool(name,{})).isError
                print("MCP MONITOR: 10/10 protocol cases, recovery and unavailable write operations")
if __name__=="__main__":asyncio.run(run())
