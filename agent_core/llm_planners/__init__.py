"""LLM planners: the slot a question goes to when no handler matches, and the models that fit it.

Off by default, and off in the demo. A planner gets the question plus the
injected memory (playbooks, vocabulary terms, learned routes, session slots;
see ``memory/injected.py``) and may return ONE canonical question for the
router to try again. It never answers, never calls tools, and its rewrite
still has to reach a handler.

    class MyPlanner:
        def plan(self, question: str, memory: dict) -> str | None:
            ...  # call your model; return e.g. "assets on L4" or None

    agent = Agent(pack, planner=MyPlanner())

The planners in this folder are loaded by name, and only when asked for:

    from agent_core import llm_planners
    agent = Agent(pack, planner=llm_planners.load("jev"))       # reads TYPESAFE_API_KEY

To add one, put ``<name>.py`` in this folder: a class with ``plan``, and the
line ``PLANNER = YourClass``. No list has to be edited. Nothing outside this
folder imports a planner module, so the rest of the package runs without any
of them, and so does the browser demo.
"""
from __future__ import annotations

import sys
from typing import Any, Protocol

from .. import registry


class Planner(Protocol):
    def plan(self, question: str, memory: dict[str, Any]) -> str | None: ...


def names() -> list[str]:
    """The planners in this folder."""
    return registry.names(sys.modules[__name__])


def load(name: str, **options: Any) -> Planner:
    """The planner ``name``, made with ``options`` (for example ``model=``). Keys come from the environment."""
    return registry.find(sys.modules[__name__], name, "planner").PLANNER(**options)
