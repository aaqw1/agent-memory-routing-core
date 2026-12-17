"""The LLM, and the models that fit it.

Off by default, and off in the demo. Rules first: the LLM is asked only when the rules did not read
every word of a question. It gets the question, the injected memory (the site's words and rules, the
playbooks, the state of the conversation; see ``memory/injected.py``) and the handler tools, and gives
back ONE tool call. It never answers, and never sees facility data. ``router/check.py`` compares the
call with what the rules did read: the agent answers, asks "did you mean ...?" first, or refuses.

    class MyLLM:
        def route(self, question: str, memory: dict, tools: list) -> dict:
            ...  # call your model with the tools; return one of:
            # {"tool": "find_assets", "args": {...}}   one call, in the tools' own form
            # {"question": "assets not operating"}     a model that can only pick: one of memory["known_questions"]
            # {"none": "why"}                          no tool fits
            # {"error": "what failed"}                 the model failed: the agent refuses, it does not guess

    agent = Agent(pack, llm=MyLLM())

The models in this folder are loaded by name, and only when asked for:

    from agent_core import llm
    agent = Agent(pack, llm=llm.load("claude", model="claude-sonnet-5-5"))
    agent = Agent(pack, llm=llm.load("jev"))       # reads TYPESAFE_API_KEY

To add one, put ``<name>.py`` in this folder: a class with ``route``, and the line
``PLANNER = YourClass``. No list has to be edited. Nothing outside this folder imports one of
these modules, so the rest of the package runs without any of them, and so does the browser demo.
"""
from __future__ import annotations

import sys
from typing import Any, Protocol

from .. import registry
from ..memory.injected import injected_memory  # noqa: F401  old name, kept for ``agent_core.llm.injected_memory``


class Planner(Protocol):
    def route(self, question: str, memory: dict[str, Any], tools: list[dict[str, Any]]) -> dict[str, Any]: ...


def names() -> list[str]:
    """The models in this folder."""
    return registry.names(sys.modules[__name__])


def load(name: str, **options: Any) -> Planner:
    """The model ``name``, made with ``options`` (for example ``model=``). Keys come from the environment."""
    return registry.find(sys.modules[__name__], name, "LLM").PLANNER(**options)
