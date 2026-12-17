"""An agent skeleton: Memory + Router & Handler + Eval, over MCP tools. No LLM required.

This package is the core: the same for every field of work and every site. A field (a domain,
such as buildings) is a folder of ``domains/``, beside this package; one site's data is a pack.
The worked example, a building, is in ``examples/snowdon/``.
"""
from .agent import Agent
from .llm import Planner
from .memory import new_session
from .pack import Pack

__all__ = ["Agent", "Pack", "Planner", "new_session"]
