"""Local stdio-only MCP application for Bob's synthetic laboratory."""
import sys

# Register before third-party library imports. Deny network endpoints and child
# processes in this dedicated lab process; no production code is affected.
def deny_external(event, args):
    if event in {"socket.connect", "socket.bind", "socket.getaddrinfo",
                 "socket.gethostbyname", "socket.gethostbyaddr", "socket.sendto",
                 "subprocess.Popen", "os.system", "os.exec", "os.posix_spawn"}:
        raise PermissionError("Bob connector lab: external communication denied")


def main():
    sys.addaudithook(deny_external)
    from mcp.server.fastmcp import FastMCP
    from mcp.types import ToolAnnotations
    import bob_connector_lab as lab
    import bob_order_flow as flow

    app = FastMCP("bob-connector-offline-lab", instructions=(
        "Fixed synthetic fixtures only. No real account, orders, trading permissions, "
        "credentials, external network or production strategy execution."), log_level="WARNING")
    hints = ToolAnnotations(readOnlyHint=True, destructiveHint=False,
                            idempotentHint=True, openWorldHint=False)

    @app.tool(annotations=hints)
    def bob_lab_status() -> dict:
        """Read lab scope and installed SDK metadata; no live compatibility claim."""
        return lab.status()

    @app.tool(annotations=hints)
    def bob_lab_catalog() -> dict:
        """Read two fictional product identities with EUR and CHF labels."""
        return lab.catalog()

    @app.tool(annotations=hints)
    def bob_lab_replay(scenario: lab.Scenario, profile: lab.Profile) -> dict:
        """Run existing Bob paper adapter with a fixed synthetic scenario and account label."""
        return lab.replay(scenario, profile)

    @app.tool(annotations=hints)
    def bob_lab_sdk_model_probe() -> dict:
        """Inspect installed connector read-only data models locally, never call DEGIRO."""
        from bob_connector_sdk_models import probe
        return probe()

    @app.tool(annotations=hints)
    def bob_lab_matrix() -> dict:
        """Run every fixed synthetic scenario against the nine isolated labels."""
        return lab.matrix()

    @app.tool(annotations=hints)
    def bob_lab_order_preparation() -> dict:
        """Read the fixed local Budget fixture and its deterministic review checksum."""
        return flow.prepare()

    @app.tool(annotations=hints)
    def bob_lab_automatic_paper_order(outcome: flow.Outcome = "FILLED") -> dict:
        """Replay one isolated paper order with an artificial outcome, never a broker order."""
        return flow.run(outcome)

    app.run(transport="stdio")


if __name__ == "__main__":
    main()
