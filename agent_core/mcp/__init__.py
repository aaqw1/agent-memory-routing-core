"""MCP: the only way facts reach the agent.

- ``McpClient``          JSON-RPC client (initialize, tools/list, tools/call)
- ``SnapshotMcpServer``  demo server answering tandem-mcp tool names from a recorded snapshot
- ``stdio.StdioTransport`` runs any MCP server as a subprocess (not available in the browser)

Adapters for live systems are in ``agent_core/systems/`` (``TandemMcpTools`` is
``systems.tandem.TandemMcpTools``; the old name here still works).
"""
from .client import InProcessTransport, McpClient, McpError
from .snapshot import SnapshotMcpServer, SnapshotTools


def snapshot_client(facility: dict) -> McpClient:
    """An MCP client wired to the in-process snapshot server."""
    return McpClient(InProcessTransport(SnapshotMcpServer(SnapshotTools(facility))))


def __getattr__(name: str):
    if name == "TandemMcpTools":        # moved to systems/tandem; loaded only when someone asks for it here
        from ..systems.tandem import TandemMcpTools
        return TandemMcpTools
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")


__all__ = ["InProcessTransport", "McpClient", "McpError", "SnapshotMcpServer", "SnapshotTools", "TandemMcpTools",
           "snapshot_client"]
