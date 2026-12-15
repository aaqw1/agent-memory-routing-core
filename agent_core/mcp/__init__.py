"""MCP: the only way facts reach the agent.

- ``McpClient``          JSON-RPC client (initialize, tools/list, tools/call)
- ``SnapshotMcpServer``  demo server answering tandem-mcp tool names from a recorded snapshot
- ``stdio.StdioTransport`` runs any MCP server as a subprocess (not available in the browser)

Adapters for live systems are in ``agent_core/systems/``.
"""
from .client import InProcessTransport, McpClient, McpError
from .snapshot import SnapshotMcpServer, SnapshotTools


def snapshot_client(facility: dict) -> McpClient:
    """An MCP client wired to the in-process snapshot server."""
    return McpClient(InProcessTransport(SnapshotMcpServer(SnapshotTools(facility))))


__all__ = ["InProcessTransport", "McpClient", "McpError", "SnapshotMcpServer", "SnapshotTools", "snapshot_client"]
