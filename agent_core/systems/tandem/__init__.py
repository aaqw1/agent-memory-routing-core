"""Tandem: a live adapter for a tandem-mcp server, and an exporter that records a facility.

- ``adapter.py``  ``TandemMcpTools``: answers the agent's tool names from a live tandem-mcp server
- ``export.py``   writes a pack's ``facility.json`` from a live facility:
                  ``python -m agent_core.systems.tandem.export <facility_urn> packs/<name>/facility.json``
- ``connect``     the adapter, set up from the environment

Credentials stay with the tandem-mcp process (its own environment); this
package never reads them.
"""
from __future__ import annotations

import os
import shlex
from typing import Mapping

from .adapter import TandemMcpTools, room_number

COMMAND, FACILITY = "TANDEM_MCP_COMMAND", "TANDEM_FACILITY_ID"


def connect(pack, env: Mapping[str, str] | None = None) -> TandemMcpTools:
    """Start tandem-mcp over stdio and wrap it.

    ``TANDEM_MCP_COMMAND``   the command that starts the server, for example
                             ``uv run --directory path/to/tandem-mcp python run_server.py``
    ``TANDEM_FACILITY_ID``   the facility urn

    Close the server when done: ``tools.client.close()``.
    """
    env = os.environ if env is None else env
    command, facility = (env.get(COMMAND) or "").strip(), (env.get(FACILITY) or "").strip()
    if not command or not facility:
        raise ValueError(f"the tandem system needs {COMMAND} and {FACILITY} in the environment")
    from ...mcp.client import McpClient
    from ...mcp.stdio import StdioTransport       # needs subprocesses: imported only when a server is started
    return TandemMcpTools(McpClient(StdioTransport(split_command(command))), facility)


def split_command(command: str) -> list[str]:
    """A command line as a list. On Windows a backslash is part of a path, and quotes around a path are dropped."""
    if os.name != "nt":
        return shlex.split(command)
    parts = shlex.split(command, posix=False)       # keeps backslashes, and also the quotes: take those off
    return [part[1:-1] if len(part) >= 2 and part[0] == part[-1] and part[0] in "\"'" else part for part in parts]


__all__ = ["TandemMcpTools", "connect", "room_number", "split_command"]
