"""AEC: buildings. Levels, rooms and tagged equipment, read from a twin or a model through MCP tools.

For now this folder wraps modules that still live where they were
(``router/handlers.py``, ``memory/session.py``); they move here step by step
(docs/RESTRUCTURE_PLAN.md).
"""
from __future__ import annotations

from typing import Any

from .. import Domain
from ...memory.session import new_session
from ...router.handlers import Handlers


class AecDomain(Domain):
    name = "aec"
    handlers = Handlers

    def new_session(self) -> dict[str, Any]:
        return new_session()


DOMAIN = AecDomain()
