"""An MCP server that answers from a recorded snapshot.

``SnapshotTools`` implements seven tool names with the same names and
arguments as tandem-mcp, over a pack's ``facility.json``.
``SnapshotMcpServer`` puts them behind the MCP JSON-RPC methods
(``initialize``, ``tools/list``, ``tools/call``), so the agent talks real MCP
messages to it, in process, with no network and no key.
"""
from __future__ import annotations

import inspect
import json
from typing import Any

from ..text import fold

PROTOCOL_VERSION = "2025-06-18"
_STR = {"type": "string"}
TOOL_SCHEMAS = {
    "list_levels": ("List all levels (floors) of the facility.", {}),
    "list_rooms": ("List all rooms of the facility.", {}),
    "list_tagged_assets_with_properties": ("List tagged assets with decoded Maximo properties.", {}),
    "list_assets_on_level": ("List tagged assets on one level.", {"level_name": _STR}),
    "list_rooms_on_level": ("List rooms on one level.", {"level_name": _STR}),
    "list_elements_in_room": ("List tagged assets bound to one room.", {"room_name": _STR}),
    "get_asset_detail": ("Get one asset by its element key.", {"element_key": _STR}),
}


class SnapshotTools:
    """Answers a subset of the tandem-mcp tool names from a recorded snapshot."""

    def __init__(self, facility: dict[str, Any]):
        self.facility = facility
        self.assets = list(facility.get("assets") or [])
        self.rooms = list(facility.get("rooms") or [])
        self.levels = list(facility.get("levels") or [])

    # ToolLayer -------------------------------------------------------------
    def call(self, name: str, args: dict[str, Any]) -> Any:
        method = getattr(self, name, None)
        if name.startswith("_") or name not in self.tool_names() or method is None:
            raise KeyError(f"tool not available in snapshot: {name}")
        return method(**{k: v for k, v in args.items() if k in self.accepts(name)})

    def accepts(self, name: str) -> set[str]:
        method = getattr(self, name, None)
        return set(inspect.signature(method).parameters) if method else set()

    @staticmethod
    def tool_names() -> list[str]:
        return list(TOOL_SCHEMAS)

    # Tools (names and arguments follow tandem-mcp) --------------------------
    def list_levels(self) -> list[dict]:
        return [dict(level) for level in self.levels]

    def list_rooms(self) -> list[dict]:
        return [dict(room) for room in self.rooms]

    def list_tagged_assets_with_properties(self) -> list[dict]:
        return [dict(asset) for asset in self.assets]

    def list_assets_on_level(self, level_name: str) -> list[dict]:
        return [dict(a) for a in self.assets if self._level_matches(a.get("level"), level_name)]

    def list_rooms_on_level(self, level_name: str) -> list[dict]:
        return [dict(r) for r in self.rooms if self._level_matches(r.get("level"), level_name)]

    def list_elements_in_room(self, room_name: str) -> list[dict]:
        wanted = fold(room_name)
        return [dict(a) for a in self.assets if any(fold(r) == wanted for r in a.get("rooms") or [])]

    def get_asset_detail(self, element_key: str) -> dict:
        for asset in self.assets:
            if asset.get("key") == element_key:
                return dict(asset)
        return {}

    @staticmethod
    def _level_matches(value: Any, wanted: str) -> bool:
        """Exact level name first; tandem-mcp also allows a partial match."""
        value, wanted = fold(value), fold(wanted)
        return bool(wanted) and (value == wanted or value.startswith(wanted + " "))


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
                          "serverInfo": {"name": f"tandem-snapshot ({self.name})", "version": "0.1.0"}}
            elif method == "ping":
                result = {}
            elif method == "tools/list":
                result = {"tools": [
                    {"name": n, "description": d,
                     "inputSchema": {"type": "object", "properties": {"facility_id": _STR, **props},
                                     "required": list(props)}}
                    for n, (d, props) in TOOL_SCHEMAS.items()]}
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
