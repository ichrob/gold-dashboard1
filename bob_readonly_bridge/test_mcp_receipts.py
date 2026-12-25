"""Read-only proof: compare historical receipt identity with order-history terms.
No manual order-preparation receipt is manufactured. No actual order IDs printed.
"""
import asyncio,json,os,sys
from pathlib import Path
from mcp import ClientSession,StdioServerParameters
from mcp.client.stdio import stdio_client
async def run(path):
    env={"BOB_READONLY_SNAPSHOT":str(Path(path).resolve()),"PATH":os.environ["PATH"]}
    params=StdioServerParameters(command=sys.executable,args=[str(Path(__file__).with_name("mcp_server.py").resolve())],env=env)
    async with stdio_client(params) as (r,w):
        async with ClientSession(r,w) as session:
            await session.initialize()
            async def read(name,args):
                result=await session.call_tool(name,args);assert not result.isError
                return result.structuredContent or json.loads(result.content[0].text)
            result=await read("bob_readonly_order_observations",{})
            n=0; missing=0; skipped=0
            for o in result["orders"]:
                e=o["receiptEvidence"]
                if e["state"]!="EXACT_REF_SIDE_QTY_RECEIPT_PENDING_AUTH":missing+=1;continue
                typ=o["orderType"]
                args=dict(brokerOrderRef=o["brokerOrderRef"],isin=e["isin"],currency=e["currency"],side=e["side"],quantity=e["quantity"],orderType=typ)
                if typ in ("LIMIT","STOP_LIMIT"):
                    if not o["limit"]:skipped+=1;continue
                    args["limit"]=o["limit"]
                if typ in ("STOP","STOP_LIMIT"):
                    if not o["stop"]:skipped+=1;continue
                    args["stop"]=o["stop"]
                if typ not in ("LIMIT","STOP","STOP_LIMIT","MARKET"):skipped+=1;continue
                response=await read("bob_readonly_compare",args)
                assert response["state"] in ("HISTORICAL_RECEIPT_IDENTITY_MATCH","REPORTED_ORDER_MATCH")
                assert not response["executionMatched"];n+=1
            print(json.dumps({"historicalIdentityComparisons":n,"withoutExactReceipt":missing,"missingTermsSkipped":skipped,"realOrdersCreated":0,"independentExecutionVerification":False}))
if __name__=="__main__":asyncio.run(run(sys.argv[1]))
