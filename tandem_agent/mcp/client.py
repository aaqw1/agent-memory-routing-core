"""A small, dependency-free MCP client (JSON-RPC 2.0).

Two transports:

- ``InProcessTransport(server)``: messages go to a Python object with
  ``handle(message)``; used by the demo's snapshot server, and in the browser.
- ``StdioTransport(command)`` (in ``stdio.py``): newline-delimited JSON-RPC over
  a subprocess's stdin/stdout, as the MCP stdio transport specifies; use it to
  run the agent against a real MCP server such as tandem-mcp.

``McpClient.call(name, args)`` sends ``tools/call`` and returns the tool's
result as plain JSON. Every exchange is kept in ``exchanges`` so the trace can
show the actual MCP messages.
"""
from __future__ import annotations

import json
from typing import Any

PROTOCOL_VERSION = "2025-06-18"
CLIENT_INFO = {"name": "tandem-agent-core", "version": "0.1.0"}


class McpError(RuntimeError):
    pass


class InProcessTransport:
    def __init__(self, server):
        self.server = server

    def request(self, message: dict[str, Any], timeout: float = 30.0) -> dict[str, Any]:
        return self.server.handle(json.loads(json.dumps(message)))

    def notify(self, message: dict[str, Any]) -> None:
        self.server.handle(json.loads(json.dumps(message)))

    def close(self) -> None:
        pass


class McpClient:
    def __init__(self, transport, keep: int = 20):
        self.transport = transport
        self.next_id = 0
        self.exchanges: list[dict[str, Any]] = []
        self.keep = keep
        self.server_info: dict[str, Any] = {}
        self.tools: list[dict[str, Any]] = []
        self._initialize()

    def _rpc(self, method: str, params: dict[str, Any] | None = None) -> Any:
        self.next_id += 1
        message = {"jsonrpc": "2.0", "id": self.next_id, "method": method, "params": params or {}}
        reply = self.transport.request(message)
        self.exchanges.append({"seq": self.next_id, "request": message, "response": reply})
        del self.exchanges[:-self.keep]
        if "error" in reply:
            raise McpError(f"{method}: {reply['error'].get('message')}")
        return reply.get("result")

    def _initialize(self) -> None:
        result = self._rpc("initialize", {"protocolVersion": PROTOCOL_VERSION, "capabilities": {},
                                          "clientInfo": CLIENT_INFO})
        self.server_info = (result or {}).get("serverInfo", {})
        self.transport.notify({"jsonrpc": "2.0", "method": "notifications/initialized"})
        self.tools = (self._rpc("tools/list") or {}).get("tools", [])

    # ToolLayer -------------------------------------------------------------
    def accepts(self, name: str) -> set[str]:
        for tool in self.tools:
            if tool.get("name") == name:
                return set((tool.get("inputSchema") or {}).get("properties", {}))
        return set()

    def call(self, name: str, args: dict[str, Any]) -> Any:
        result = self._rpc("tools/call", {"name": name, "arguments": args}) or {}
        if result.get("isError"):
            text = " ".join(c.get("text", "") for c in result.get("content", []))
            raise McpError(f"{name}: {text}")
        structured = result.get("structuredContent")
        if isinstance(structured, dict):
            return structured["result"] if set(structured) == {"result"} else structured
        texts = [c.get("text", "") for c in result.get("content", []) if c.get("type") == "text"]
        if len(texts) == 1:
            try:
                return json.loads(texts[0])
            except json.JSONDecodeError:
                return texts[0]
        parsed = []
        for text in texts:  # some servers send one content block per list item
            try:
                parsed.append(json.loads(text))
            except json.JSONDecodeError:
                parsed.append(text)
        return parsed

    def close(self) -> None:
        self.transport.close()
