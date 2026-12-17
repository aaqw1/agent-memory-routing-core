"""Serve a pack's handler tools over MCP (stdio): its handlers, called with arguments instead of words.

    python -m agent_core.mcp.handler_server [packs/snowdon] [--live NAME] [--log calls.jsonl]
    python path/to/scripts/handler_server.py [...]        # the same, started from any folder

An MCP client (Claude Desktop, Claude Code, your own agent) lists the tools and its model fills in the
arguments. Each call runs the same playbook, data tools and handler as a question in the chat, on the
pack's saved data (or on a live system with ``--live``), and returns the answer as text and as JSON.

Arguments are checked before anything runs: a tool, an argument or a value the pack does not know is
answered with ``isError`` and what is allowed, so the model can correct itself. What is not checked here
is whether the arguments are what the user meant: in a chat turn, that is the router's part.
``--log`` appends one line per call (tool, arguments, refused or not), as a receipt of what was called.
"""
from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path
from typing import Any

from ..agent import Agent
from ..memory import routed_memory
from ..pack import Pack

PROTOCOL_VERSION = "2025-06-18"
DEFAULT_PACK = Path(__file__).resolve().parents[2] / "packs" / "snowdon"
UNCHECKED = "(Not checked: no router compared these arguments with the user's own words.)"


class HandlerMcpServer:
    """MCP methods over an agent's handler tools. ``handle`` takes and returns JSON-RPC dicts."""

    def __init__(self, agent: Agent, log: Path | None = None):
        self.agent = agent
        self.tools = agent.pack.domain.handler_tools(agent.pack)
        self.names = [tool["name"] for tool in self.tools]
        self.log = log
        memory = routed_memory(agent.pack, agent.pack.domain.new_session())
        site = {k: v for k, v in memory.items() if k not in ("session", "version", "known_questions", "brief")}
        # What a client's model is told once: the site's words and how the handlers count. The same memory
        # the agent's LLM gets, so that a client reads a word of the site the way the site does.
        self.instructions = ("Tools that answer questions about " + memory["brief"]["subject"] + " from its data. "
                             "Fill in the arguments so they say all of what the user asked; when no tool can, say so "
                             "instead of answering a narrower question. A word that is not in the glossary "
                             "below is yours to confirm with the user. Results are not checked against the "
                             "user's words. This site: " + json.dumps(site, ensure_ascii=False, sort_keys=True))

    def handle(self, message: dict[str, Any]) -> dict[str, Any] | None:
        method, msg_id = message.get("method"), message.get("id")
        if msg_id is None:
            return None         # a notification, e.g. notifications/initialized
        if method == "initialize":
            result = {"protocolVersion": PROTOCOL_VERSION, "capabilities": {"tools": {"listChanged": False}},
                      "serverInfo": {"name": f"handler tools ({self.agent.pack.name})", "version": "0.1.0"},
                      "instructions": self.instructions}
        elif method == "ping":
            result = {}
        elif method == "tools/list":
            result = {"tools": self.tools}
        elif method == "tools/call":
            params = message.get("params") or {}
            if not isinstance(params, dict):
                return _error(msg_id, -32602, "params must be an object")
            name = params.get("name")
            if name not in self.names:
                return _error(msg_id, -32602, f'unknown tool "{name}" (tools: {", ".join(self.names)})')
            result = self.call(name, params.get("arguments") or {})
        else:
            return _error(msg_id, -32601, f"unknown method {method}")
        return {"jsonrpc": "2.0", "id": msg_id, "result": result}

    def call(self, name: str, args: Any) -> dict[str, Any]:
        try:
            turn = self.agent.call_handler(name, args)
        except ValueError as exc:      # an argument or a value the pack does not know: say what is allowed
            self.receipt(name, args, str(exc))
            return {"content": [{"type": "text", "text": str(exc)}], "isError": True}
        except Exception as exc:        # a fault below the handler: report it, keep serving
            self.receipt(name, args, f"failed: {exc}")
            return {"content": [{"type": "text", "text": f"the handler tool failed: {type(exc).__name__}: {exc}"}],
                    "isError": True}
        out = self.agent.pack.domain.handler_output(turn)
        if turn.get("failed"):          # the data source failed: the text says so, and it is not an answer
            self.receipt(name, args, f'failed: {out["text"]}')
            return {"content": [{"type": "text", "text": out["text"]}], "isError": True}
        out["checked"] = False          # nothing compared the arguments with what the user said
        self.receipt(name, args, "")
        return {"content": [{"type": "text", "text": out["text"] + "\n" + UNCHECKED}], "structuredContent": out,
                "isError": False}

    def receipt(self, name: str, args: Any, refused: str) -> None:
        if self.log:
            with self.log.open("a", encoding="utf-8") as out:
                out.write(json.dumps({"at": int(time.time()), "tool": name, "arguments": args,
                                      "refused": refused}, ensure_ascii=False) + "\n")


def _error(msg_id: Any, code: int, message: str) -> dict[str, Any]:
    return {"jsonrpc": "2.0", "id": msg_id, "error": {"code": code, "message": message}}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Serve a pack's handler tools over MCP (stdio).")
    parser.add_argument("pack", nargs="?", type=Path, default=DEFAULT_PACK, help="the pack folder (default: Snowdon)")
    parser.add_argument("--live", metavar="NAME", help="answer from a live system in agent_core/systems/")
    parser.add_argument("--log", type=Path, help="append one line per call to this file")
    args = parser.parse_args(argv)
    pack = Pack.load(args.pack)
    tools = None
    if args.live:
        from .. import systems
        tools = systems.connect(args.live, pack)
    server = HandlerMcpServer(Agent(pack, tools=tools), args.log)
    sys.stdin.reconfigure(encoding="utf-8", errors="replace")
    sys.stdout.reconfigure(encoding="utf-8", newline="\n")
    for line in sys.stdin:
        try:
            message = json.loads(line)
        except (ValueError, RecursionError):
            continue                    # not a protocol line
        if not isinstance(message, dict):
            continue
        try:
            reply = server.handle(message)
        except Exception as exc:        # one bad message must not stop the server
            reply = _error(message.get("id"), -32603, f"{type(exc).__name__}: {exc}")
        if reply is not None:
            sys.stdout.write(json.dumps(reply, ensure_ascii=False) + "\n")
            sys.stdout.flush()
    return 0


if __name__ == "__main__":
    sys.exit(main())
