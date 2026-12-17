"""Serve a pack's recorded snapshot as an MCP server over stdio.

    python -m agent_core.mcp.serve PACK

The same server the demo runs inside the page, behind the MCP stdio transport
(one JSON-RPC message per line). It lets you try a live connection without an
account, and stands in for a real server in tests:

    MCP_SERVER_COMMAND="python -m agent_core.mcp.serve examples/snowdon/pack" python -m agent_core --live mcp_server --trace
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

from ..pack import Pack
from .snapshot import SnapshotMcpServer


def main() -> int:
    if len(sys.argv) != 2:
        sys.exit("usage: python -m agent_core.mcp.serve PACK   (PACK: a folder with a pack.json)")
    folder = Path(sys.argv[1])
    pack = Pack.load(folder)            # its domain names the tools
    if not pack.facility:
        sys.exit(f"{folder} has no facility.json to serve")
    server = SnapshotMcpServer(pack.domain.snapshot_tools(pack.facility), name=pack.name)
    for stream in (sys.stdin, sys.stdout):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8")
    for line in sys.stdin:
        try:
            message = json.loads(line)
        except json.JSONDecodeError:
            continue                    # not a protocol line
        reply = server.handle(message)
        if reply is not None:
            sys.stdout.write(json.dumps(reply, ensure_ascii=False) + "\n")
            sys.stdout.flush()
    return 0


if __name__ == "__main__":
    sys.exit(main())
