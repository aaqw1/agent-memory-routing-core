"""Systems: where the facts come from, live. One folder per system, found by name.

``mcp_server`` is the plain case: any MCP server that already offers the tools
the pack's playbooks name is connected as it is. A server with names or
shapes of its own needs an adapter: a folder here with ``connect``. A tool that
only exports a snapshot of one field's data belongs to that domain (for
buildings: ``domains/aec/revit/``).

A system folder may hold two things:

- a live adapter: ``connect(pack, env)`` returns a tools object with
  ``call(name, args)``, which is all the agent needs (``Agent(pack, tools=...)``).
  Addresses and credentials come from the environment, never from a pack;
- an exporter, run as a command (``python -m agent_core.systems.<name>.export``),
  that writes a pack's snapshot for offline and demo use, when it serves any field.

    from agent_core import Agent, Pack, systems
    pack = Pack.load("path/to/pack")
    agent = Agent(pack, tools=systems.connect("mcp_server", pack))  # reads MCP_SERVER_COMMAND

To add a system, add a folder here. No list has to be edited, and nothing
outside this folder imports a system, so the rest of the package (and the
browser demo) runs without any of them.
"""
from __future__ import annotations

import sys
from types import ModuleType
from typing import Any, Mapping

from .. import registry


def names() -> list[str]:
    """The systems in this folder."""
    return registry.names(sys.modules[__name__])


def load(name: str) -> ModuleType:
    """The module of the system ``name``."""
    return registry.find(sys.modules[__name__], name, "system")


def connect(name: str, pack, env: Mapping[str, str] | None = None) -> Any:
    """Tools for the live system ``name``. ``env`` is the environment to read (the real one when left out)."""
    system = load(name)
    if not hasattr(system, "connect"):
        raise ValueError(f'the system "{name}" has no live adapter here; it only exports a snapshot')
    return system.connect(pack, env)
