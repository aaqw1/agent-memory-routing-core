"""Serve a pack's recorded snapshot as an MCP server over stdio.

    python -m agent_core.mcp.serve [packs/snowdon]

The same server the demo runs inside the page, behind the MCP stdio transport
(one JSON-RPC message per line). It lets you try a live connection without an
account, and stands in for a real server in tests:

    MCP_SERVER_COMMAND="python -m agent_core.mcp.serve packs/snowdon" python -m agent_core --live mcp_server --trace
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

from .snapshot import SnapshotMcpServer, SnapshotTools


def main() -> int:
    folder = Path(sys.argv[1]) if len(sys.argv) > 1 else Path(__file__).resolve().parents[2] / "packs" / "snowdon"
    facility = json.loads((folder / "facility.json").read_text(encoding="utf-8"))
    server = SnapshotMcpServer(SnapshotTools(facility), name=folder.name)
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
