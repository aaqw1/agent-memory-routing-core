"""Start the handler-tool MCP server from any folder (an MCP client may not start it in this repository).

    python path/to/scripts/handler_server.py [pack] [--live NAME] [--log calls.jsonl]

The same as ``python -m agent_core.mcp.handler_server``; see that module.
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from agent_core.mcp.handler_server import main  # noqa: E402

sys.exit(main())
