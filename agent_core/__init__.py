"""An agent skeleton: Memory + Router & Handler + Eval, over MCP tools. No LLM required.

The worked example is a facility agent for the Snowdon Towers sample. The building's data lives in a
pack (``packs/``), the logic of buildings in ``domains/aec/``, the languages in ``locale/``; the rest
of this code is the same for any field.
"""
from .agent import Agent
from .llm import Planner
from .memory import new_session
from .pack import Pack

__all__ = ["Agent", "Pack", "Planner", "new_session"]
