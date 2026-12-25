import asyncio,json,os,sys,tempfile
from pathlib import Path
from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client
from test_bridge import fixture,I,J,STAMP
async def run():
    with tempfile.TemporaryDirectory() as d:
        p=Path(d)/"fixture.json"
        def write(value):
            q=p.with_suffix(".tmp");q.write_text(json.dumps(value));os.replace(q,p)
        first=fixture();write(first)
        params=StdioServerParameters(command=sys.executable,args=[str(Path(__file__).with_name("mcp_server.py").resolve())],env={"BOB_READONLY_SNAPSHOT":str(p),"PATH":os.environ.get("PATH","")})
        async with stdio_client(params) as (r,w):
            async with ClientSession(r,w) as session:
                await session.initialize()
                async def catalog():
                    res=await session.call_tool("bob_readonly_catalog",{});assert not res.isError
                    return res.structuredContent or json.loads(res.content[0].text)
                assert (await catalog())["products"][0]["isin"]==I
                new=fixture();new["audit"]["items"][0]["isin"]=J;new["audit"]["listUploadedAt"]=STAMP;write(new)
                assert (await catalog())["products"][0]["isin"]==J
                write(first);bad=await session.call_tool("bob_readonly_catalog",{});assert bad.isError
                write(new);assert (await catalog())["products"][0]["isin"]==J
                print("LIVE LOCAL MCP REFRESH 4/4 (synthetic atomic updates and rollback rejection)")
if __name__=="__main__": asyncio.run(run())
