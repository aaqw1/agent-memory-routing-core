"""Any MCP server that already offers the tools the pack's playbooks name. No adapter.

When a server's tool names, arguments and results are the ones the handlers
use, nothing has to be written: the agent sends one ``tools/call`` per tool,
and the trace shows exactly those calls. When a server has its own names or
shapes, write an adapter instead: a folder in ``systems/`` whose ``connect``
returns tools that answer with records shaped like the domain's snapshot tools
(for buildings: ``domains/aec/snapshot.py`` over a pack's ``facility.json``).

    MCP_SERVER_COMMAND   the command that starts the server (stdio), for example
                         ``python -m agent_core.mcp.serve packs/snowdon``
    MCP_SERVER_ARGS      optional: a JSON object of arguments added to every call,
                         for example ``{"facility_id": "urn:..."}``

Credentials stay with the server's own process; this package never reads them.
"""
from __future__ import annotations

import json
import os
from typing import Any, Mapping

COMMAND, ARGS = "MCP_SERVER_COMMAND", "MCP_SERVER_ARGS"


class McpServerTools:
    """``call(name, args)`` on a live MCP server, with the same fixed arguments added to every call."""

    def __init__(self, client, fixed: dict[str, Any] | None = None):
        self.client = client
        self.fixed = dict(fixed or {})

    def call(self, name: str, args: dict[str, Any]) -> Any:
        return self.client.call(name, {**self.fixed, **args})


def connect(pack, env: Mapping[str, str] | None = None) -> McpServerTools:
    """Start the server and check that it offers every tool the pack's playbooks call.

    Close the server when done: ``tools.client.close()``.
    """
    env = os.environ if env is None else env
    command = (env.get(COMMAND) or "").strip()
    if not command:
        raise ValueError(f"the mcp_server system needs {COMMAND} in the environment (the command that starts the server)")
    try:
        fixed = json.loads(env.get(ARGS) or "{}")
    except json.JSONDecodeError as error:
        raise ValueError(f"{ARGS} is not JSON: {error}") from None
    if not isinstance(fixed, dict):
        raise ValueError(f"{ARGS} must be a JSON object, for example {{\"facility_id\": \"...\"}}")
    from ...mcp.client import McpClient
    from ...mcp.stdio import StdioTransport, split_command    # needs subprocesses: imported only when used
    try:
        client = McpClient(StdioTransport(split_command(command)))
    except OSError as error:
        raise ValueError(f"could not start the server ({command}): {error}") from None
    needed = sorted({tool for playbook in pack.skill.playbooks.values() for tool in playbook["tools"]})
    offered = {tool.get("name") for tool in client.tools}
    missing = [tool for tool in needed if tool not in offered]
    if missing:
        name = client.server_info.get("name", "the server")
        client.close()
        raise ValueError(f"{name} does not offer {', '.join(missing)}, which the playbooks of this pack call. "
                         "A server with other tool names needs an adapter (see agent_core/systems/__init__.py).")
    return McpServerTools(client, fixed)
