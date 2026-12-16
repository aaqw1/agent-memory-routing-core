"""MCP: the only way facts reach the agent.

- ``McpClient``          JSON-RPC client (initialize, tools/list, tools/call)
- ``SnapshotMcpServer``  demo server answering a domain's data tools from a recorded snapshot
- ``stdio.StdioTransport`` runs any MCP server as a subprocess (not available in the browser)

The other direction is ``handler_server``: it offers a pack's handler tools to an LLM app (run it as a
command; see that module). Each call it gets runs a handler, which asks for facts through the client above.

Adapters for live systems are in ``agent_core/systems/``.
"""
from .client import InProcessTransport, McpClient, McpError
from .snapshot import SnapshotMcpServer, SnapshotTools


def snapshot_client(pack, facility: dict | None = None) -> McpClient:
    """An MCP client wired to the in-process snapshot server: the pack's domain names the tools, and they
    answer from ``facility`` (the pack's own ``facility.json`` when left out)."""
    return McpClient(InProcessTransport(SnapshotMcpServer(pack.domain.snapshot_tools(
        pack.facility if facility is None else facility))))


__all__ = ["InProcessTransport", "McpClient", "McpError", "SnapshotMcpServer", "SnapshotTools", "snapshot_client"]
