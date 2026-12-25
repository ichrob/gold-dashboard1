"""Local stdio-only, read-only MCP for explicitly supplied private evidence."""
import sys
from bob_read_evidence import read_export, summary


def _deny_external(event, args):
    if event in {"socket.connect", "socket.bind", "socket.sendto", "socket.getaddrinfo",
                 "subprocess.Popen", "os.system", "os.exec", "os.posix_spawn"}:
        raise PermissionError("Bob read evidence: no external communication")


def main():
    if len(sys.argv) != 2:
        raise SystemExit("Supply one explicit private export path")
    sys.addaudithook(_deny_external)
    from mcp.server.fastmcp import FastMCP
    from mcp.types import ToolAnnotations
    result = read_export(sys.argv[1])
    app = FastMCP("bob-read-evidence", instructions="Saved read-only observations; never a quote or trade approval.", log_level="WARNING")
    hints = ToolAnnotations(readOnlyHint=True, destructiveHint=False, idempotentHint=True, openWorldHint=False)

    @app.tool(annotations=hints)
    def bob_read_evidence_summary() -> dict:
        """Return aggregate verified mapping status and original snapshot clocks."""
        return summary(result)

    @app.tool(annotations=hints)
    def bob_read_evidence_product(isin: str) -> dict:
        """Return exact observed identity/currency, no quote or order action."""
        product = next((p for p in result["products"] if p["isin"] == isin), None)
        return {"readOnly": True, "tradeApproved": False, "product": product}

    app.run(transport="stdio")


if __name__ == "__main__":
    main()
