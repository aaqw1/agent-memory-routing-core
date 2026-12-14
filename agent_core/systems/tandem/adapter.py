"""Run the agent against a live tandem-mcp server.

tandem-mcp returns Tandem's own shapes (element keys, level references, model
URNs). ``TandemMcpTools`` reads three facility-wide tools (``READS``), maps them
to the shape the handlers use, and answers the other tool names from that, the
same way the snapshot server does.

Two consequences, stated rather than hidden:

- A playbook's ``tools:`` line limits which tool *names a handler may ask for*.
  This adapter serves every name from the same three reads, so those three
  tools are what actually reaches the server, whatever the handler asked.
- The trace shows the MCP messages that really went out, and marks an answer
  the adapter derived from them as ``mcp / adapter`` instead of inventing a
  ``tools/call`` that never happened.

An adapter that sends one MCP call per tool name has neither caveat; this one
trades them for three cached reads instead of one call per question.

    from agent_core.mcp import McpClient
    from agent_core.mcp.stdio import StdioTransport
    from agent_core.systems.tandem import TandemMcpTools

    client = McpClient(StdioTransport(["uv", "run", "--directory", "<tandem-mcp>", "python", "run_server.py"]))
    agent = Agent(Pack.load("packs/<yours>"), tools=TandemMcpTools(client, "<facility urn>"))

Credentials stay with the tandem-mcp process (its own environment); this
package never reads them.
"""
from __future__ import annotations

import re
import time
from typing import Any

from ...mcp.client import McpClient
from ...mcp.snapshot import SnapshotTools


def room_number(name: str) -> str:
    match = re.search(r"([A-Za-z]?\d{1,4}[A-Za-z]?)\s*$", name or "")     # "Stair S1" has a number too
    return match.group(1).upper() if match else ""


class TandemMcpTools:
    READS = ("list_levels", "list_rooms", "list_tagged_assets_with_properties")   # what reaches the server

    def __init__(self, client: McpClient, facility_id: str, ttl_seconds: float = 300.0):
        self.client = client
        self.facility_id = facility_id
        self.ttl = ttl_seconds
        self._view: SnapshotTools | None = None
        self._loaded = 0.0

    def _facility(self) -> SnapshotTools:
        if self._view is None or time.monotonic() - self._loaded > self.ttl:
            args = {"facility_id": self.facility_id}
            levels = self.client.call("list_levels", args) or []
            rooms = self.client.call("list_rooms", args) or []
            assets = self.client.call("list_tagged_assets_with_properties", args) or []
            level_name = {lv.get("key"): lv.get("name", "") for lv in levels}
            seen: dict[str, float] = {}
            for lv in sorted(levels, key=lambda lv: float(lv.get("elevation") or 0)):
                seen.setdefault(lv.get("name", ""), round(float(lv.get("elevation") or 0), 2))
            rooms = [{"key": r.get("key"), "name": r.get("name", ""), "number": room_number(r.get("name", "")),
                      "level": level_name.get(r.get("level_ref"), "")} for r in rooms]
            # Same order as this folder's export.py and systems/revit/export.py, so answers read the same either way.
            rooms.sort(key=lambda r: (r["level"], r["number"], r["name"]))
            self._view = SnapshotTools({
                "levels": [{"name": n, "elevation_ft": e} for n, e in seen.items() if n],
                "rooms": rooms,
                "assets": sorted([{
                    "key": a.get("key"), "name": a.get("name", ""), "classification": a.get("classification") or "",
                    "level": a.get("level") or "", "rooms": list(a.get("rooms") or []),
                    "source": {"Mark": ((a.get("lookup") or {}).get("mark") or [""])[0]},
                    "properties": dict(a.get("properties") or {}),
                } for a in assets], key=lambda a: str(a["properties"].get("Maximo ID", ""))),
            })
            self._loaded = time.monotonic()
        return self._view

    def call(self, name: str, args: dict[str, Any]) -> Any:
        return self._facility().call(name, args)
