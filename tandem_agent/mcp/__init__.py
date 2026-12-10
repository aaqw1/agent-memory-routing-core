"""MCP: the only way facts reach the agent.

- ``McpClient``          JSON-RPC client (initialize, tools/list, tools/call)
- ``SnapshotMcpServer``  demo server answering tandem-mcp tool names from a recorded snapshot
- ``TandemMcpTools``     adapter for a live tandem-mcp server (credentials stay in that process)
- ``stdio.StdioTransport`` runs any MCP server as a subprocess (not available in the browser)
"""
from .client import InProcessTransport, McpClient, McpError
from .snapshot import SnapshotMcpServer, SnapshotTools
from .tandem import TandemMcpTools


def snapshot_client(facility: dict) -> McpClient:
    """An MCP client wired to the in-process snapshot server."""
    return McpClient(InProcessTransport(SnapshotMcpServer(SnapshotTools(facility))))


__all__ = ["InProcessTransport", "McpClient", "McpError", "SnapshotMcpServer", "SnapshotTools", "TandemMcpTools",
           "snapshot_client"]
