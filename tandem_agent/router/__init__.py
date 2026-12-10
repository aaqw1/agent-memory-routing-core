"""Router & Handler: send a known request straight to its tools.

- ``rules``    question -> entities -> one intent, by a fixed, documented order
- ``learned``  phrasings solved before (approved through Eval) rewrite a question
               into a command the rules already understand
- ``handlers`` one handler per intent; each answers only through MCP tool calls

When no rule matches, the question goes to the optional LLM planner (off in the
demo), and otherwise to an explicit "can't answer" that Eval keeps for review.
"""
from .handlers import Handlers
from .learned import LearnedRoutes
from .rules import Parsed, decide, is_option_reply, parse

__all__ = ["Handlers", "LearnedRoutes", "Parsed", "decide", "is_option_reply", "parse"]
