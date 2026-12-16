"""An MCP server that answers from a recorded snapshot.

``SnapshotTools`` answers a domain's data tools from a pack's ``facility.json``:
the domain names the tools and writes one method per tool (for buildings:
``domains/aec/snapshot.py``, with the names and arguments of the live server).
``SnapshotMcpServer`` puts them behind the MCP JSON-RPC methods
(``initialize``, ``tools/list``, ``tools/call``), so the agent talks real MCP
messages to it, in process, with no network and no key.
"""
from __future__ import annotations

import inspect
import json
from typing import Any

PROTOCOL_VERSION = "2025-06-18"


class SnapshotTools:
    """A domain's data tools over a recorded snapshot. A domain subclasses this: ``SCHEMAS`` names each
    tool (``{name: (description, inputSchema)}``) and a method of the same name answers it."""

    SCHEMAS: dict[str, tuple[str, dict[str, Any]]] = {}
    server_name = "snapshot"            # how the server introduces itself (serverInfo)

    def __init__(self, facility: dict[str, Any]):
        self.facility = facility

    # ToolLayer -------------------------------------------------------------
    def call(self, name: str, args: dict[str, Any]) -> Any:
        method = getattr(self, name, None)
        if name.startswith("_") or name not in self.tool_names() or method is None:
            raise KeyError(f"tool not available in snapshot: {name}")
        return method(**{k: v for k, v in args.items() if k in self.accepts(name)})

    def accepts(self, name: str) -> set[str]:
        method = getattr(self, name, None)
        return set(inspect.signature(method).parameters) if method else set()

    @classmethod
    def tool_names(cls) -> list[str]:
        return list(cls.SCHEMAS)


class SnapshotMcpServer:
    """MCP server methods over SnapshotTools. ``handle`` takes and returns JSON-RPC dicts."""

    def __init__(self, tools: SnapshotTools, name: str = "snapshot"):
        self.tools = tools
        self.name = name

    def handle(self, message: dict[str, Any]) -> dict[str, Any] | None:
        method, msg_id = message.get("method"), message.get("id")
        if msg_id is None:
            return None  # notification, e.g. notifications/initialized
        try:
            if method == "initialize":
                result = {"protocolVersion": PROTOCOL_VERSION, "capabilities": {"tools": {}},
                          "serverInfo": {"name": f"{self.tools.server_name} ({self.name})", "version": "0.1.0"}}
            elif method == "ping":
                result = {}
            elif method == "tools/list":
                result = {"tools": [{"name": n, "description": d, "inputSchema": schema}
                                    for n, (d, schema) in self.tools.SCHEMAS.items()]}
            elif method == "tools/call":
                params = message.get("params") or {}
                data = self.tools.call(params.get("name", ""), params.get("arguments") or {})
                result = {"content": [{"type": "text", "text": json.dumps(data, ensure_ascii=False)}],
                          "structuredContent": {"result": data}, "isError": False}
            else:
                return {"jsonrpc": "2.0", "id": msg_id, "error": {"code": -32601, "message": f"unknown method {method}"}}
        except (KeyError, TypeError) as exc:   # unknown tool, or a required argument is missing
            result = {"content": [{"type": "text", "text": str(exc)}], "isError": True}
        return {"jsonrpc": "2.0", "id": msg_id, "result": result}
