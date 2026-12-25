"""Fixed local stdio MCP server, uses authorized snapshots supplied by the host."""
import os, sys
from pathlib import Path
# Do not grant network, browser, process launch, order or file-write capabilities.
def guard(event,args):
    if event in {"socket.connect","socket.bind","socket.getaddrinfo","socket.gethostbyname","socket.sendto","subprocess.Popen","os.system","os.exec","os.posix_spawn"}: raise PermissionError("external activity disabled")
def main():
    from bridge import load_snapshot, summary, compare, replace_snapshot
    path=os.environ["BOB_READONLY_SNAPSHOT"]
    from monitor import at_read, health, delta
    snapshot=load_snapshot(path)
    previous=None
    def current():
        nonlocal snapshot,previous
        new=replace_snapshot(snapshot,load_snapshot(path))
        if new != snapshot:
            previous,snapshot=snapshot,new
        return snapshot
    sys.addaudithook(guard)
    from mcp.server.fastmcp import FastMCP
    from mcp.types import ToolAnnotations
    app=FastMCP("bob-readonly-bridge", log_level="WARNING", instructions="Authorized read-only snapshots only. Never place, modify or cancel orders; no externally fetched data or broker execution confirmation.")
    hints=ToolAnnotations(readOnlyHint=True, destructiveHint=False,idempotentHint=True,openWorldHint=False)
    @app.tool(annotations=hints)
    def bob_readonly_summary()->dict:
        return summary(current())
    @app.tool(annotations=hints)
    def bob_readonly_catalog()->dict:
        s=at_read(current())
        return {"schema":s["schema"],"auditAt":s["auditAt"],"listAt":s["listAt"],"products":s["products"]}
    @app.tool(annotations=hints)
    def bob_readonly_order_observations()->dict:
        s=current()
        return {"source":"snaptrade_order_history","fetchedAt":s["snaptradeOrdersFetchedAt"],"orders":s["orders"],"activities":s["activities"],"activitiesReadSucceeded":s["activitiesReadSucceeded"],"realOrdersCreated":0}
    @app.tool(annotations=hints)
    def bob_readonly_compare(brokerOrderRef:str,isin:str,currency:str,side:str,quantity:str,limit:str|None=None,orderType:str="LIMIT",stop:str|None=None)->dict:
        return compare(current(),dict(brokerOrderRef=brokerOrderRef,isin=isin,currency=currency,side=side,quantity=quantity,limit=limit,orderType=orderType,stop=stop))
    @app.tool(annotations=hints)
    def bob_readonly_health()->dict:
        # Invalid/missing/rolled-back input must not appear healthy or silently
        # turn the last good observation into a current broker reading.
        try:
            s=current()
        except (OSError,ValueError,KeyError,TypeError):
            return {"monitorSchema":"bob-readonly-monitor-v3","scope":"READ_ONLY_OBSERVATIONS",
                    "state":"SNAPSHOT_UNAVAILABLE_OR_REJECTED","lastValidSnapshotAt":snapshot["fetchedAt"],
                    "brokerExecutionVerified":0,"canSubmitOrder":False,"realOrdersCreated":0}
        return {**health(s),"state":"OBSERVATIONS_AVAILABLE","transition":delta(previous,s)}
    app.run(transport="stdio")
if __name__=="__main__": main()
